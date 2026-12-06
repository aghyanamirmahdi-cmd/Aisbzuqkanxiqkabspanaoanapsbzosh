"""Import همه مدل‌ها تا metadata کامل باشد (برای Alembic و create_all)."""
from app.core import models as _core  # noqa
from app.users import models as _users  # noqa
from app.modules import models as _modules  # noqa
from app.modules.impl import mindtrack as _mindtrack  # noqa
from app.modules.impl import anki as _anki  # noqa
from app.subscriptions import models as _subs  # noqa
from app.files import models as _files  # noqa
from app.notifications import models as _notif  # noqa
from app.modules.impl.smart_screen import models as _smart_screen  # noqa
from app.modules.impl.study_space import models as _study_space  # noqa
from app.modules.impl.question_bank import models as _question_bank  # noqa
from app.botlink import models as _botlink  # noqa

from app.modules.impl.marketplace import models as _marketplace  # noqa

from app.modules.impl.games import models as _games  # noqa
