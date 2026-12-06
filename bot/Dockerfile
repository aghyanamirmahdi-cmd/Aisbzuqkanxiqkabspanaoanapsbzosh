FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY . .
RUN useradd -m bot && chown -R bot /app
USER bot
# فقط کتابخانهٔ استاندارد؛ نیازی به pip install نیست. Render مقدار PORT را می‌دهد (سرور /ping همان‌جا گوش می‌کند).
CMD ["python", "telegram_bot.py"]
