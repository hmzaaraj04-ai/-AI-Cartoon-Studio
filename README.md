# AI Cartoon Studio PRO — Animated Video

Features:
- Cloudflare Workers AI FLUX Schnell image generation
- Character profile and storyboard helpers
- Video Studio: generate 2–6 scene images and animate each scene with Wan 2.2 image-to-video
- Combine animated scene clips into MP4, with optional Arabic/French/English/Spanish narration and optional MP3 music
- Keep the previous still-image camera-motion MP4 export as a fallback

## Streamlit Secrets

```toml
CLOUDFLARE_ACCOUNT_ID = "your_account_id"
CLOUDFLARE_API_TOKEN = "your_api_token"
```

Never commit credentials to GitHub.

## AI animation backend

The Animate Scene button calls the public Hugging Face Space used by the open-source NiftyVid project (Wan 2.2). It does not require a Hugging Face token or paid API key. The upstream GPU is shared and community-hosted: it may cold-start, queue, rate-limit, become unavailable, or change its interface. Each scene is limited to about 3.5 seconds (upstream maximum 4.5 seconds) to stay within the free Space's runtime limit. This is not a guaranteed unlimited or permanent free service.

## Important limitations

- Wan 2.2 generates a short moving clip from each scene image and motion prompt; character identity can still drift between clips.
- Animate scenes one at a time. Start with 2 scenes to test the free shared GPU.
- Streamlit Cloud may time out or run out of resources during long generations or video assembly.
- Text-to-speech needs internet access.
- Cloudflare image-generation quotas and charges depend on your Cloudflare account.
