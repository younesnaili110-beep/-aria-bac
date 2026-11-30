# ARIA

ARIA combines a mobile-friendly web chat, a Telegram bot, and Gemini AI. The Python server is `main.py`; the Android wrapper is in `android-app/`.

## Render

Create a Render Blueprint from this repository and provide `BOT_TOKEN` and `GEMINI_API_KEY` as secret environment variables. Never commit these values. The web page's **ربط حساب تيليغرام** button pairs a browser session with the chat that sent `/pair` to the bot.

## Android APK

Run the **Build ARIA Android APK** workflow from the GitHub Actions tab. Download the `aria-android-apk` artifact and install `app-debug.apk`. The app asks for the published HTTPS Render URL on first launch.

