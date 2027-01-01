"""کارهای عادی اکانت اصلی (Telethon). هیچ‌کدام خودش تصمیم نمی‌گیرد؛ تأیید مالک در actions.py است.

هر تابع فقط روی یک گیرنده کار می‌کند (ارسال انبوه وجود ندارد) و از Account.act رد می‌شود (FloodWait).
"""
import io
import re
from datetime import timedelta

from .identity import SendRefused

SERVICE_IDS = {777000, 42777}
FILE_TIMEOUT = 120
CODE = re.compile(r"(?:login code|کد\s*ورود|کد\s*تأیید|کد\s*تایید|verification code)[\s\S]{0,80}?(?<!\d)\d(?:[ -]?\d){4,5}(?!\d)"
                  r"|(?<!\d)\d{5,6}(?!\d)[\s\S]{0,40}?(?:login code|کد\s*ورود)", re.I)
INVITE = re.compile(r"(?:https?://)?t\.me/(?:\+|joinchat/)([\w-]+)")
PUBLIC = re.compile(r"(?:@|(?:https?://)?t\.me/)([A-Za-z]\w{3,31})/?")


def _norm(text) -> str:
    return " ".join((text or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").split()).casefold()


def looks_like_code(text) -> bool:
    return bool(CODE.search(text or ""))


def secret(message) -> bool:
    """پیام رسمی تلگرام، فوروارد آن، یا متنی که شبیه کد ورود است."""
    origin = getattr(getattr(message, "fwd_from", None), "from_id", None)
    return (getattr(message, "chat_id", None) in SERVICE_IDS
            or getattr(origin, "user_id", None) in SERVICE_IDS
            or looks_like_code(getattr(message, "raw_text", "")))


def _preview(message) -> str:
    return " ".join((message.raw_text or "").split())[:1500] or "[رسانه]"


class Ops:
    def find_chats(self, name, only_rooms=False) -> list:
        """همهٔ چت‌هایی که نامشان عبارت را دارد (دقیق‌ها اول). انتخاب بین آن‌ها با مالک است."""
        async def run():
            wanted = _norm(name).lstrip("@")
            found = []
            for d in await self._visible_dialogs():
                room = bool(getattr(d, "is_group", False) or getattr(d, "is_channel", False))
                username = getattr(getattr(d, "entity", None), "username", None) or ""
                if not d.name or (only_rooms and not room):
                    continue
                exact = _norm(d.name) == wanted or username.casefold() == wanted
                if wanted and (exact or wanted in _norm(d.name)):
                    kind = ("گروه" if getattr(d, "is_group", False) else "کانال") if room else "شخص"
                    found.append((not exact, {"id": d.id, "name": d.name, "kind": kind, "username": username}))
            return [chat for _, chat in sorted(found, key=lambda x: x[0])]

        return self.act(run)

    def find_members(self, chat_id, name) -> list:
        async def run():
            found = []
            for user in await self.client.get_participants(await self._peer(chat_id), search=name, limit=10):
                if getattr(user, "bot", False) or getattr(user, "is_self", False):
                    continue
                full = " ".join(filter(None, (user.first_name, user.last_name))) or str(user.id)
                found.append({"id": user.id, "name": full, "username": getattr(user, "username", None) or ""})
            return found

        return self.act(run)

    async def _peer(self, chat_id):
        if chat_id in SERVICE_IDS:
            raise SendRefused("service_chat")
        await self._ready()
        return await self.client.get_input_entity(chat_id)

    async def _message(self, peer, message_id):
        message = await self.client.get_messages(peer, ids=message_id)
        if message is None:
            raise SendRefused("message_gone")
        if secret(message):
            raise SendRefused("login_code")
        return message

    def recent_messages(self, chat_id, mine=False, contains="") -> list:
        """[(شماره، خلاصه)] تازه‌ترین اول."""
        async def run():
            peer, found = await self._peer(chat_id), []
            for message in await self.client.get_messages(peer, limit=60):
                if secret(message) or getattr(message, "action", None) or (mine and not message.out):
                    continue
                if contains and _norm(contains) not in _norm(message.raw_text):
                    continue
                found.append((message.id, _preview(message)))
            return found

        return self.act(run)

    def send_text(self, chat_id, text, reply_to=None, schedule=None):
        async def run():
            peer = await self._peer(chat_id)
            if reply_to:
                await self._message(peer, reply_to)
            return (await self.client.send_message(peer, text, reply_to=reply_to, schedule=schedule,
                                                   parse_mode=None)).id

        return self.act(run, outgoing=text)

    def forward(self, source_id, message_id, target_id):
        async def run():
            source, target = await self._peer(source_id), await self._peer(target_id)
            message = await self._message(source, message_id)
            if message.raw_text:
                self.recent.append(message.raw_text.strip())
            await self.client.forward_messages(target, message_id, source)

        return self.act(run)

    async def _own(self, chat_id, message_id):
        peer = await self._peer(chat_id)
        if not (await self._message(peer, message_id)).out:
            raise SendRefused("not_mine")
        return peer

    def edit(self, chat_id, message_id, text):
        async def run():
            await self.client.edit_message(await self._own(chat_id, message_id), message_id, text, parse_mode=None)

        return self.act(run, outgoing=text)

    def delete(self, chat_id, message_id):
        async def run():
            await self.client.delete_messages(await self._own(chat_id, message_id), [message_id], revoke=True)

        return self.act(run)

    def react(self, chat_id, message_id, emoji):
        async def run():
            from telethon.tl.functions.messages import SendReactionRequest
            from telethon.tl.types import ReactionEmoji

            await self.client(SendReactionRequest(peer=await self._peer(chat_id), msg_id=message_id,
                                                  reaction=[ReactionEmoji(emoticon=emoji)]))

        return self.act(run)

    def send_file(self, chat_id, data, name, kind, caption="", emoji=""):
        """kind: photo | document | sticker."""
        async def run():
            file = io.BytesIO(data)
            file.name = name
            extra = {"force_document": kind == "document"}
            if kind == "sticker":
                from telethon.tl.types import DocumentAttributeSticker, InputStickerSetEmpty

                extra["attributes"] = [DocumentAttributeSticker(alt=emoji, stickerset=InputStickerSetEmpty())]
            await self.client.send_file(await self._peer(chat_id), file, caption=caption or None,
                                        parse_mode=None, **extra)

        return self.act(run, outgoing=caption or None, timeout=FILE_TIMEOUT)

    def unread(self, chats=10, each=20) -> list:
        """[(شناسه، نام، تعداد، خط‌ها)]؛ چیزی را خوانده‌شده نمی‌کند."""
        async def run():
            result, size = [], 0
            for d in await self._visible_dialogs():
                count = getattr(d, "unread_count", 0)
                if not count or not d.name:
                    continue
                lines = []
                for message in await self.client.get_messages(d.entity, limit=min(count, each)):
                    if message.out or secret(message):
                        continue
                    sender = getattr(message.sender, "first_name", None) or d.name
                    line = f"{sender}: {_preview(message)}"
                    if size + len(line) > 8000:
                        break
                    size += len(line)
                    lines.append(line)
                result.append((d.id, d.name, count, lines[::-1]))
                if len(result) >= chats:
                    break
            return result

        return self.act(run)

    def waiting(self, now, days=7, limit=20) -> list:
        """پی‌وی‌هایی که آخرین پیامشان جواب نگرفته، و گروه‌هایی که تگ نخوانده دارند. چیزی خوانده‌شده نمی‌شود."""
        async def run():
            found = []
            for d in await self._visible_dialogs():
                last = getattr(d, "message", None)
                if last is None or not d.name or getattr(d, "archived", False):
                    continue
                entity = getattr(d, "entity", None)
                item = {"name": d.name, "when": last.date, "text": ""}
                if getattr(d, "is_group", False):
                    item["mentions"] = getattr(d, "unread_mentions_count", 0)
                    if not item["mentions"]:
                        continue
                elif getattr(d, "is_channel", False) or last.out or secret(last) or now - last.date > timedelta(days) \
                        or any(getattr(entity, flag, False) for flag in ("bot", "is_self", "support")):
                    continue
                else:
                    item["text"] = _preview(last)
                found.append(item)
                if len(found) >= limit:
                    break
            return found

        return self.act(run)

    def history(self, chat_id, start, end, limit=500, size=12000) -> tuple:
        """([(زمان، فرستنده، نام، متن)] قدیمی اول، آیا کل بازه جا نشد). یک درخواست محدود."""
        async def run():
            messages = await self.client.get_messages(await self._peer(chat_id), limit=limit, offset_date=end)
            rows, total = [], 0
            for message in messages:  # تازه‌ترین اول
                if message.date < start:
                    return rows[::-1], False
                if secret(message) or getattr(message, "action", None) or not message.raw_text:
                    continue
                name = "من" if message.out else getattr(message.sender, "first_name", None) or ""
                text = " ".join(message.raw_text.split())[:500]
                total += len(text)
                if total > size:
                    return rows[::-1], True
                rows.append((message.date, getattr(message, "sender_id", None), name, text))
            return rows[::-1], len(messages) >= limit

        return self.act(run, timeout=FILE_TIMEOUT)

    def last_message(self, chat_id):
        """(زمان، آیا از من) آخرین پیام چت؛ خالی: None."""
        async def run():
            for message in await self.client.get_messages(await self._peer(chat_id), limit=1):
                return message.date, bool(message.out)

        return self.act(run)

    def replied(self, chat_id, since) -> bool:
        """آیا طرف پس از since چیزی (متن یا رسانه) فرستاده؛ محتوا خوانده نمی‌شود."""
        async def run():
            messages = await self.client.get_messages(await self._peer(chat_id), limit=50)
            return any(not m.out and m.date > since and not getattr(m, "action", None) for m in messages)

        return self.act(run)

    def active_chats(self, now, days=3, limit=8) -> list:
        """پی‌وی آدم‌ها (نه ربات و نه آرشیوشده) با پیام در چند روز اخیر."""
        async def run():
            found = []
            for d in await self._visible_dialogs():
                last = getattr(d, "message", None)
                if last is None or not d.name or getattr(d, "archived", False) or getattr(d, "is_group", False) \
                        or getattr(d, "is_channel", False) or now - last.date > timedelta(days) \
                        or any(getattr(getattr(d, "entity", None), f, False) for f in ("bot", "is_self", "support")):
                    continue
                found.append({"id": d.id, "name": d.name, "kind": "شخص", "username": ""})
                if len(found) >= limit:
                    break
            return found

        return self.act(run)

    def mark_read(self, chat_id):
        async def run():
            await self.client.send_read_acknowledge(await self._peer(chat_id))

        return self.act(run)

    def scheduled(self, chat_id) -> list:
        """[(شماره، زمان، خلاصه)] پیام‌های زمان‌بندی‌شدهٔ همان چت در خود تلگرام."""
        async def run():
            peer = await self._peer(chat_id)
            return [(m.id, m.date, _preview(m))
                    for m in await self.client.get_messages(peer, limit=20, scheduled=True) if not secret(m)]

        return self.act(run)

    def cancel_scheduled(self, chat_id, message_id):
        async def run():
            from telethon.tl.functions.messages import DeleteScheduledMessagesRequest

            await self.client(DeleteScheduledMessagesRequest(peer=await self._peer(chat_id), id=[message_id]))

        return self.act(run)

    def pin(self, chat_id, message_id, on=True):
        async def run():
            peer = await self._peer(chat_id)
            if on:
                await self.client.pin_message(peer, message_id, notify=False)
            else:
                await self.client.unpin_message(peer, message_id)

        return self.act(run)

    def preview_join(self, link) -> dict:
        """عنوان مقصد پیش از عضویت. فقط لینک دعوت یا یوزرنیم عمومی."""
        async def run():
            await self._ready()
            invite = INVITE.fullmatch(link)
            if invite:
                from telethon.tl.functions.messages import CheckChatInviteRequest

                info = await self.client(CheckChatInviteRequest(invite[1]))
                title = getattr(info, "title", None) or getattr(getattr(info, "chat", None), "title", None)
                return {"name": title or "?", "invite": invite[1]}
            public = PUBLIC.fullmatch(link)
            if not public:
                raise SendRefused("bad_link")
            entity = await self.client.get_entity(public[1])
            if not getattr(entity, "title", None):  # کاربر یا ربات؛ عضویت معنی ندارد
                raise SendRefused("not_a_group")
            return {"name": entity.title, "username": public[1]}

        return self.act(run)

    def join(self, target):
        async def run():
            await self._ready()
            if target.get("invite"):
                from telethon.tl.functions.messages import ImportChatInviteRequest

                await self.client(ImportChatInviteRequest(target["invite"]))
            else:
                from telethon.tl.functions.channels import JoinChannelRequest

                await self.client(JoinChannelRequest(await self.client.get_input_entity(target["username"])))

        return self.act(run)

    def leave(self, chat_id):
        async def run():
            for d in await self._visible_dialogs():
                # delete_dialog روی چت خصوصی تاریخچه را پاک می‌کند؛ فقط گروه و کانال
                if d.id == chat_id and (getattr(d, "is_group", False) or getattr(d, "is_channel", False)):
                    return await self.client.delete_dialog(d.entity)
            raise SendRefused("not_a_group")

        return self.act(run)
