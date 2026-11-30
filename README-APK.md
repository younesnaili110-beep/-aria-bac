# ARIA Android APK

This Android app opens the published ARIA web service in a secure HTTPS WebView. The website, Gemini API, Telegram bot, and reminder scheduler still run on the server.

## Deploy the server on Render

1. Upload `main.py` and `render.yaml` to the root of a GitHub repository.
2. In Render, create a **Blueprint** from that repository. Render will ask for `BOT_TOKEN` and `GEMINI_API_KEY`; enter them in the dashboard, not in the repository.
3. After deployment, copy the service's HTTPS URL. The Android app asks for this URL the first time it opens.

## Build the APK with GitHub Actions

1. Include the `android-app/` folder and `.github/workflows/build-android-apk.yml` in the same GitHub repository.
2. In the repository, open **Actions** → **Build ARIA Android APK** → **Run workflow**.
3. When the workflow finishes, download the `aria-android-apk` artifact and extract `app-debug.apk`.
4. Install the APK on the Android phone. On first launch, enter the HTTPS Render URL for ARIA.

The APK keeps that URL on the phone and has a **تغيير الرابط** button if it needs to be updated. It does not store the Gemini key or Telegram bot token.

## Server configuration

The Render service still needs the `BOT_TOKEN` and `GEMINI_API_KEY` environment variables. The app needs the server to be published and reachable over HTTPS before it can load.

