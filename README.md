# AI Cartoon Studio PRO

A Streamlit app for AI cartoon image generation using Cloudflare Workers AI (FLUX Schnell), plus character profiles, storyboard prompts, and a session gallery.

## Deploy
1. Upload `app.py`, `requirements.txt`, and `README.md` to the root of your GitHub repository.
2. In Streamlit Community Cloud, reboot/redeploy the app.
3. Open App settings → Secrets and add:

```toml
CLOUDFLARE_ACCOUNT_ID = "your_account_id"
CLOUDFLARE_API_TOKEN = "your_api_token"
```

Never commit API tokens to GitHub.

## Current scope
This version generates still images and creates planning prompts. It does not render finished videos. Cloudflare model access, quotas, and pricing depend on your Cloudflare account.
