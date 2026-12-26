# AI Cartoon Studio PRO — Video Studio

Features:
- Cloudflare Workers AI FLUX Schnell image generation
- Character profile and storyboard helpers
- Video Studio: generate 2–6 scene images, add captions, optional spoken narration (Arabic/French/English/Spanish), optional MP3 music, export vertical MP4
- Gentle camera zoom and transitions

Streamlit Secrets:
```toml
CLOUDFLARE_ACCOUNT_ID = "your_account_id"
CLOUDFLARE_API_TOKEN = "your_api_token"
```
Never commit credentials to GitHub.

Limitations: this release builds videos from still images with camera movement and transitions; it does not generate full AI character animation. Text-to-speech needs internet access. Video rendering can use significant memory/CPU on Streamlit Cloud. Cloudflare quotas and charges depend on your account.
