# AI Cartoon Studio PRO

A Streamlit creative workspace for cartoon image generation, character prompt design, story planning, and a session gallery.

## Features
- Professional dark studio interface
- Cloudflare Workers AI image generation with FLUX.1 Schnell
- Character prompt builder
- Scene/storyboard planning
- Downloadable generated images
- Streamlit Secrets support for credentials

## Deploy
1. Push `app.py` and `requirements.txt` to your GitHub repository.
2. Deploy the repository with Streamlit Community Cloud.
3. In Streamlit app Settings → Secrets, add:

```toml
CLOUDFLARE_ACCOUNT_ID = "your_account_id"
CLOUDFLARE_API_TOKEN = "your_api_token"
```

Never commit secrets to GitHub.

## Notes
- Image generation requires a Cloudflare Workers AI account and valid API token.
- Cloudflare usage may be subject to plan limits and charges. Check your account's current pricing and usage.
- This version prepares storyboards but does not render video files.
