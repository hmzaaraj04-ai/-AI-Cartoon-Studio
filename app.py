import base64
import io
import json
import requests
import streamlit as st
from PIL import Image

st.set_page_config(
    page_title="AI Cartoon Studio PRO",
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------- Theme ----------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"] { font-family: Inter, sans-serif; }
.stApp {
    background:
      radial-gradient(circle at 12% 8%, rgba(124,58,237,.20), transparent 28%),
      radial-gradient(circle at 88% 12%, rgba(14,165,233,.12), transparent 26%),
      #0b1020;
    color: #eef2ff;
}
[data-testid="stSidebar"] { background: #10172b; border-right: 1px solid #27324d; }
.block-container { padding-top: 2rem; max-width: 1400px; }
.hero {
    padding: 1.5rem 1.7rem; border: 1px solid #303b5c; border-radius: 22px;
    background: linear-gradient(120deg, rgba(124,58,237,.22), rgba(14,165,233,.10));
    margin-bottom: 1.2rem;
}
.hero h1 { font-size: 2.25rem; margin: 0; color: #fff; }
.hero p { color: #b9c4df; margin: .45rem 0 0 0; }
.panel {
    background: rgba(18,27,49,.86); border: 1px solid #2b3859;
    border-radius: 18px; padding: 1.1rem 1.2rem; margin-bottom: .9rem;
}
.small-muted { color: #9eaccb; font-size: .9rem; }
div.stButton > button {
    border: 0; border-radius: 12px; font-weight: 700;
    background: linear-gradient(90deg,#7c3aed,#2563eb); color: white;
    min-height: 2.8rem;
}
div.stButton > button:hover { border: 1px solid #a78bfa; color: white; }
[data-testid="stMetric"] {
    background: #141e36; border: 1px solid #2b3859;
    padding: 14px; border-radius: 14px;
}
</style>
""", unsafe_allow_html=True)

# ---------- State ----------
if "gallery" not in st.session_state:
    st.session_state.gallery = []
if "last_story" not in st.session_state:
    st.session_state.last_story = ""

# ---------- Secrets / API ----------
def get_secret(name, default=""):
    try:
        value = st.secrets.get(name, default)
        return str(value) if value is not None else default
    except Exception:
        return default

def cloudflare_configured():
    return bool(get_secret("CLOUDFLARE_ACCOUNT_ID") and get_secret("CLOUDFLARE_API_TOKEN"))

def generate_image(prompt: str, steps: int = 4):
    account_id = get_secret("CLOUDFLARE_ACCOUNT_ID")
    api_token = get_secret("CLOUDFLARE_API_TOKEN")
    if not account_id or not api_token:
        raise RuntimeError(
            "Cloudflare is not connected yet. Add CLOUDFLARE_ACCOUNT_ID and "
            "CLOUDFLARE_API_TOKEN in Streamlit app Settings → Secrets."
        )

    model = "@cf/black-forest-labs/flux-1-schnell"
    endpoint = (
        f"https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{model}"
    )
    response = requests.post(
        endpoint,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        },
        json={"prompt": prompt[:2048], "steps": int(steps)},
        timeout=180,
    )
    try:
        payload = response.json()
    except Exception:
        raise RuntimeError(f"Cloudflare returned an unreadable response (HTTP {response.status_code}).")

    if response.status_code >= 400 or not payload.get("success", False):
        errors = payload.get("errors") or []
        message = "; ".join(str(e.get("message", e)) for e in errors) or f"HTTP {response.status_code}"
        raise RuntimeError(message)

    encoded = (payload.get("result") or {}).get("image")
    if not encoded:
        raise RuntimeError("The model response did not contain an image.")
    return base64.b64decode(encoded)

def make_prompt(description, style, shot, lighting, ratio):
    return (
        f"{description.strip()}. "
        f"Visual style: {style}. Camera/composition: {shot}. "
        f"Lighting: {lighting}. Aspect ratio intention: {ratio}. "
        "High-quality polished cartoon illustration, clean readable shapes, "
        "expressive character acting, detailed coherent background, "
        "professional animation concept art, no text, no watermark."
    )

# ---------- Sidebar ----------
with st.sidebar:
    st.markdown("## 🎬 AI CARTOON STUDIO")
    st.caption("PRO • Creative workspace")
    page = st.radio(
        "WORKSPACE",
        ["🏠 Dashboard", "✨ Image Generator", "🧑‍🎨 Character Lab",
         "🎞️ Scene & Storyboard", "🗂️ My Gallery", "⚙️ Settings"],
        label_visibility="visible",
    )
    st.divider()
    if cloudflare_configured():
        st.success("Image engine connected")
    else:
        st.warning("Image engine not connected")
    st.caption("Build stories. Design worlds. Create cartoons.")

# ---------- Header ----------
st.markdown(
    '<div class="hero"><h1>AI Cartoon Studio <span style="color:#a78bfa">PRO</span></h1>'
    '<p>Your creative workspace for cartoon characters, scenes and visual stories.</p></div>',
    unsafe_allow_html=True,
)

if page == "🏠 Dashboard":
    st.subheader("Welcome to your studio")
    st.write("Create a character, generate a scene, and collect your artwork in one place.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Saved artworks", len(st.session_state.gallery))
    c2.metric("Image engine", "Connected" if cloudflare_configured() else "Setup needed")
    c3.metric("Workspace", "Ready")
    st.markdown('<div class="panel"><h3>🚀 Start creating</h3>'
                '<p class="small-muted">Use Image Generator for a new cartoon illustration, '
                'Character Lab to design a recurring character, or Scene & Storyboard to plan a short.</p></div>',
                unsafe_allow_html=True)
    if not cloudflare_configured():
        st.info("Next step: connect your Cloudflare Workers AI credentials in Settings → Secrets. "
                "Your API token must never be added to GitHub or shared in chat.")
    if st.session_state.gallery:
        st.subheader("Recent creations")
        cols = st.columns(min(3, len(st.session_state.gallery)))
        for i, item in enumerate(st.session_state.gallery[-3:]):
            with cols[i]:
                st.image(item["bytes"], use_container_width=True)
                st.caption(item["prompt"][:90])

elif page == "✨ Image Generator":
    st.subheader("✨ AI Image Generator")
    left, right = st.columns([1.05, 1])
    with left:
        description = st.text_area(
            "Describe the image you want",
            placeholder="A brave little fox wearing a blue explorer jacket, standing in a magical Atlas mountain village...",
            height=150,
        )
        style = st.selectbox("Cartoon style", [
            "Polished 2D animation concept art",
            "Minimalist 2D cartoon",
            "3D family animation",
            "Anime-inspired cartoon",
            "Storybook illustration",
        ])
        shot = st.selectbox("Composition", [
            "Wide cinematic shot", "Medium character shot",
            "Full-body character view", "Close-up portrait",
        ])
        lighting = st.selectbox("Lighting", [
            "Soft cinematic lighting", "Warm sunset lighting",
            "Bright colorful daylight", "Moody fantasy lighting",
        ])
        ratio = st.selectbox("Target format", [
            "Vertical 9:16 (Shorts / Reels)", "Landscape 16:9 (YouTube)",
            "Square 1:1 (Social post)",
        ])
        steps = st.select_slider("Quality steps", options=[4, 6, 8], value=4)
        generate = st.button("✨ Generate cartoon image", use_container_width=True)
    with right:
        st.markdown('<div class="panel"><h3>🪄 Prompt tips</h3>'
                    '<p class="small-muted">Describe the character, clothing, expression, location, action, '
                    'and mood. Keep recurring character descriptions consistent between scenes.</p>'
                    '<p class="small-muted">Example: “A cheerful young inventor with curly dark hair, '
                    'round glasses and a yellow jacket, smiling inside a colorful workshop.”</p></div>',
                    unsafe_allow_html=True)
        st.markdown('<div class="panel"><h3>📐 Output</h3>'
                    '<p class="small-muted">The image model returns an illustration. The selected format '
                    'is used as creative guidance; exact dimensions depend on the model output.</p></div>',
                    unsafe_allow_html=True)

    if generate:
        if not description.strip():
            st.warning("Please describe your image first.")
        elif not cloudflare_configured():
            st.error("Image generation is not connected. Open Settings and follow the Secrets instructions.")
        else:
            prompt = make_prompt(description, style, shot, lighting, ratio)
            with st.spinner("Creating your cartoon image... this can take a little while."):
                try:
                    image_bytes = generate_image(prompt, steps)
                    st.session_state.gallery.append({
                        "bytes": image_bytes,
                        "prompt": description.strip(),
                        "style": style,
                    })
                    st.success("Your image is ready!")
                    st.image(image_bytes, caption=description, use_container_width=True)
                    st.download_button(
                        "⬇️ Download image",
                        data=image_bytes,
                        file_name="ai-cartoon-studio.png",
                        mime="image/jpeg",
                    )
                except Exception as exc:
                    st.error(f"Image generation failed: {exc}")

elif page == "🧑‍🎨 Character Lab":
    st.subheader("🧑‍🎨 Character Lab")
    st.write("Create a reusable character description to keep your cartoon consistent.")
    name = st.text_input("Character name", placeholder="Example: Sami")
    age = st.text_input("Age / character type", placeholder="Example: 12-year-old boy")
    appearance = st.text_area("Appearance", placeholder="Hair, face, clothes, colors, accessories...")
    personality = st.text_area("Personality and expressions", placeholder="Curious, funny, brave...")
    if st.button("Build character prompt", use_container_width=True):
        if not name.strip() or not appearance.strip():
            st.warning("Add at least a character name and appearance.")
        else:
            character_prompt = (
                f"Original cartoon character named {name}. {age}. "
                f"Appearance: {appearance}. Personality: {personality}. "
                "Create a clean full-body character reference sheet, front view, "
                "expressive friendly face, consistent outfit, simple neutral background."
            )
            st.session_state.last_story = character_prompt
            st.success("Character prompt prepared. Copy it into Image Generator.")
            st.code(character_prompt)
            st.button("Go to Image Generator", on_click=lambda: st.session_state.update())

elif page == "🎞️ Scene & Storyboard":
    st.subheader("🎞️ Scene & Storyboard")
    story_title = st.text_input("Project title", placeholder="The Little Explorer")
    story = st.text_area("Story or scene description", height=170,
                         placeholder="Describe what happens in this scene...")
    scene_count = st.slider("Number of scenes to plan", 1, 8, 3)
    if st.button("Create storyboard outline", use_container_width=True):
        if not story.strip():
            st.warning("Write a story or scene description first.")
        else:
            st.session_state.last_story = story
            st.success(f"Storyboard outline for: {story_title or 'Untitled project'}")
            for i in range(scene_count):
                st.markdown(f"**Scene {i+1}**")
                st.write(f"Visual beat {i+1}: Choose one important moment from your story: {story[:220]}")
            st.info("This creates a planning outline. Automatic video rendering is a later feature.")

elif page == "🗂️ My Gallery":
    st.subheader("🗂️ My Gallery")
    if not st.session_state.gallery:
        st.info("Your generated images will appear here.")
    else:
        cols = st.columns(2)
        for i, item in enumerate(reversed(st.session_state.gallery)):
            with cols[i % 2]:
                st.image(item["bytes"], use_container_width=True)
                st.caption(item["prompt"])
                st.download_button(
                    "Download",
                    data=item["bytes"],
                    file_name=f"cartoon-artwork-{i+1}.jpg",
                    mime="image/jpeg",
                    key=f"download_{i}",
                )

elif page == "⚙️ Settings":
    st.subheader("⚙️ Settings")
    st.markdown("### Connect Cloudflare Workers AI")
    st.write("The API credentials belong in Streamlit Secrets, not in your Python code or GitHub repository.")
    st.code(
        'CLOUDFLARE_ACCOUNT_ID = "your_cloudflare_account_id"\n'
        'CLOUDFLARE_API_TOKEN = "your_cloudflare_api_token"',
        language="toml",
    )
    st.markdown(
        "1. Open your app in Streamlit Community Cloud.\n"
        "2. Open **Manage app → ⋮ → Settings → Secrets**.\n"
        "3. Paste the two lines above, replacing the example values with your own.\n"
        "4. Save. Streamlit will restart the app."
    )
    st.caption("Your Cloudflare account ID is not a password. Your API token is secret; never share it.")
    st.markdown("### Engine status")
    st.write("Connected" if cloudflare_configured() else "Not connected yet")
    st.markdown("### Current model")
    st.code("@cf/black-forest-labs/flux-1-schnell")

st.divider()
st.caption("AI Cartoon Studio PRO • Image generation requires your own Cloudflare Workers AI credentials. "
           "Video generation is not enabled in this version.")
