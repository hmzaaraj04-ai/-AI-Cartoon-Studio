import base64
import io
import json
import requests
import streamlit as st
from PIL import Image

st.set_page_config(page_title="AI Cartoon Studio PRO", page_icon="🎬", layout="wide")

# ---------- Theme ----------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"] {font-family: Inter, sans-serif;}
.stApp {background: radial-gradient(circle at 15% 0%, #202d52 0, #0b1020 38%, #090d18 100%); color:#f5f7ff;}
[data-testid="stSidebar"] {background:linear-gradient(180deg,#111a30,#0b1020); border-right:1px solid #263653;}
.block-container {max-width:1240px; padding-top:2rem; padding-bottom:3rem;}
.hero {padding:28px 30px; border:1px solid #33476b; border-radius:22px; background:linear-gradient(120deg,rgba(40,66,112,.88),rgba(48,31,83,.82)); margin-bottom:22px; box-shadow:0 14px 45px #0004;}
.hero h1 {font-size:2.15rem; font-weight:800; color:white; margin:0;}
.hero p {color:#cbd7f1; font-size:1rem; margin:.45rem 0 0;}
.panel {padding:18px 20px; border:1px solid #293957; border-radius:16px; background:rgba(18,28,49,.72); margin:10px 0;}
.smallmuted {color:#aab9d5; font-size:.9rem;}
div.stButton > button, div.stDownloadButton > button {border-radius:11px; font-weight:700; min-height:2.7rem;}
.stTextArea textarea, .stTextInput input {border-radius:10px;}
div[data-testid="stMetric"] {background:rgba(23,37,65,.8); padding:14px; border:1px solid #2d4164; border-radius:14px;}
</style>
""", unsafe_allow_html=True)

# ---------- Session state ----------
defaults = {
    "gallery": [],
    "generated_image": None,
    "character_prompt": "",
    "storyboard": [],
    "last_prompt": "",
    "api_status": "",
}
for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

# ---------- Helpers ----------
def header(title, subtitle):
    st.markdown(f'<div class="hero"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)

def cloudflare_credentials():
    account = st.secrets.get("CLOUDFLARE_ACCOUNT_ID", "")
    token = st.secrets.get("CLOUDFLARE_API_TOKEN", "")
    return account, token

def call_cloudflare(prompt):
    account, token = cloudflare_credentials()
    if not account or not token:
        raise RuntimeError("API credentials are missing. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in Streamlit → App settings → Secrets.")
    model = "@cf/black-forest-labs/flux-1-schnell"
    endpoint = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}"
    response = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"prompt": prompt},
        timeout=180,
    )
    try:
        payload = response.json()
    except Exception:
        payload = {"error": response.text}
    if not response.ok or payload.get("success") is False:
        raise RuntimeError(f"Cloudflare API returned HTTP {response.status_code}: {payload}")
    result = payload.get("result", {})
    encoded = result.get("image") if isinstance(result, dict) else None
    if not encoded:
        raise RuntimeError(f"The API response did not contain an image: {payload}")
    return Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")

def make_prompt(description, style, ratio, mood, lighting, quality, character):
    parts = [description.strip(), f"Visual style: {style}", f"Composition: {ratio}",
             f"Mood: {mood}", f"Lighting: {lighting}", quality]
    if character.strip():
        parts.append(f"Character consistency reference: {character.strip()}")
    return ". ".join(p for p in parts if p)

def image_bytes(img):
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()

# ---------- Sidebar ----------
st.sidebar.markdown("# 🎬 AI Cartoon Studio")
st.sidebar.caption("Your creative cartoon workspace")
pages = ["Dashboard", "Image Generator", "Character Lab", "Storyboard", "My Gallery", "Settings"]
page = st.sidebar.radio("WORKSPACE", pages, label_visibility="visible")
st.sidebar.divider()
st.sidebar.markdown("**Engine**")
st.sidebar.caption("Cloudflare Workers AI · FLUX Schnell")
st.sidebar.caption("Images are generated when API access is configured.")

# ---------- Dashboard ----------
if page == "Dashboard":
    header("Create. Imagine. Animate.", "A professional workspace for planning cartoon characters, scenes and AI-generated artwork.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Saved images", len(st.session_state.gallery))
    c2.metric("Storyboard scenes", len(st.session_state.storyboard))
    c3.metric("Generator", "FLUX Schnell")
    st.markdown("### Your creative tools")
    cards = [
        ("🖼️ Image Generator", "Write a prompt, choose the visual settings and generate artwork."),
        ("🧑‍🎨 Character Lab", "Build a character description to reuse across scenes."),
        ("🎞️ Storyboard", "Break a story into scenes and prepare prompts."),
        ("🗂️ My Gallery", "Review and download images from this session."),
    ]
    cols = st.columns(2)
    for i, (name, desc) in enumerate(cards):
        with cols[i % 2]:
            st.markdown(f'<div class="panel"><h3>{name}</h3><div class="smallmuted">{desc}</div></div>', unsafe_allow_html=True)
    st.info("Start with Character Lab if you want the same character to appear consistently in several images.")
    if st.button("Open Image Generator", type="primary"):
        st.session_state["nav_to_generator"] = True
        st.rerun()

# ---------- Image Generator ----------
elif page == "Image Generator":
    header("AI Image Generator", "Describe your idea and customize the look before creating your image.")
    left, right = st.columns([1.15, .85], gap="large")
    with left:
        st.markdown("### 1 · Your idea")
        description = st.text_area(
            "Image description",
            placeholder="Example: A young explorer with a red backpack standing in a magical forest, smiling, surrounded by glowing fireflies...",
            height=150,
            help="Mention the subject, action, environment and important details.",
        )
        template = st.selectbox("Quick prompt ideas", [
            "Custom prompt", "Funny animal character", "Magical fantasy scene",
            "Historical storytelling scene", "Educational cartoon scene", "YouTube Shorts thumbnail"
        ])
        if template != "Custom prompt":
            examples = {
                "Funny animal character": "A funny expressive little fox wearing a blue jacket, standing in a colorful village.",
                "Magical fantasy scene": "A young adventurer discovering a glowing ancient castle in an enchanted forest.",
                "Historical storytelling scene": "A cinematic cartoon illustration of an ancient market with merchants and colorful fabrics.",
                "Educational cartoon scene": "A friendly cartoon teacher explaining the solar system to children in a bright classroom.",
                "YouTube Shorts thumbnail": "A dramatic expressive cartoon character reacting with surprise, bold clear composition and vivid background."
            }
            if st.button("Use selected idea"):
                st.session_state["prompt_prefill"] = examples[template]
                st.rerun()
        if st.session_state.get("prompt_prefill") and not description:
            description = st.session_state["prompt_prefill"]
            st.caption("Suggested prompt loaded. You can edit it above.")

        st.markdown("### 2 · Visual settings")
        style = st.selectbox("Art style", [
            "Minimalist 2D cartoon", "Detailed 2D animation", "3D family animation",
            "Anime illustration", "Comic book illustration", "Storybook illustration",
            "Watercolor cartoon", "Flat vector cartoon"
        ])
        mood = st.selectbox("Mood", ["Joyful and playful", "Epic and adventurous", "Mysterious", "Peaceful", "Dramatic", "Funny"])
        lighting = st.selectbox("Lighting", ["Soft cinematic lighting", "Bright daylight", "Golden hour", "Night glow", "Studio lighting"])
        ratio = st.selectbox("Composition", ["Vertical 9:16 (Shorts / Reels)", "Square 1:1", "Landscape 16:9", "Portrait 4:5"])
        character = st.text_area("Character consistency (optional)", value=st.session_state.character_prompt, height=90,
                                 placeholder="Paste your saved character description here to keep its look consistent.")
        extra = st.text_input("Extra details (optional)", placeholder="e.g. no text, clean background, expressive face")
        if extra.strip():
            description = (description + ". " + extra).strip()
        create = st.button("✨ Generate Image", type="primary", use_container_width=True)
    with right:
        st.markdown("### 3 · Preview")
        if st.session_state.generated_image is not None:
            st.image(st.session_state.generated_image, use_container_width=True)
            st.download_button("⬇️ Download PNG", image_bytes(st.session_state.generated_image),
                               file_name="ai-cartoon.png", mime="image/png", use_container_width=True)
        else:
            st.markdown('<div class="panel"><h3>🖼️ Your artwork will appear here</h3><p class="smallmuted">Write a description, choose your settings, then press Generate Image.</p></div>', unsafe_allow_html=True)
        if st.session_state.last_prompt:
            with st.expander("View last prompt"):
                st.write(st.session_state.last_prompt)

    if create:
        if not description.strip():
            st.warning("Please write an image description before generating.")
        else:
            final_prompt = make_prompt(description, style, ratio, mood, lighting,
                                       "High quality, polished composition, coherent details.", character)
            st.session_state.last_prompt = final_prompt
            with st.spinner("Creating your image. This may take a little while..."):
                try:
                    result = call_cloudflare(final_prompt)
                    st.session_state.generated_image = result
                    st.session_state.gallery.append(result.copy())
                    st.success("Image generated successfully!")
                    st.rerun()
                except Exception as error:
                    st.error(str(error))

# ---------- Character Lab ----------
elif page == "Character Lab":
    header("Character Lab", "Create a reusable character profile for consistent cartoon storytelling.")
    with st.form("character_form"):
        name = st.text_input("Character name", placeholder="e.g. Sami")
        age = st.text_input("Age / type", placeholder="e.g. young adult, friendly robot, small fox")
        face = st.text_area("Face and appearance", placeholder="Face shape, eyes, hair, skin/fur, distinguishing features...", height=90)
        clothes = st.text_input("Clothing and accessories", placeholder="e.g. yellow hoodie, blue trousers, red backpack")
        colors = st.text_input("Main colors", placeholder="e.g. yellow, navy blue and white")
        personality = st.text_input("Personality", placeholder="e.g. curious, funny, brave")
        character_submit = st.form_submit_button("✨ Build Character Profile", type="primary")
    if character_submit:
        if not face.strip():
            st.warning("Add at least a short appearance description.")
        else:
            profile = (f"Original cartoon character named {name or 'Unnamed Character'}. Type/age: {age or 'not specified'}. "
                       f"Appearance: {face}. Clothing and accessories: {clothes or 'not specified'}. "
                       f"Color palette: {colors or 'harmonious colors'}. Personality: {personality or 'friendly'}. "
                       "Maintain the exact same face, hairstyle, outfit, colors, body proportions and visual identity in every image.")
            st.session_state.character_prompt = profile
            st.success("Character profile created.")
    if st.session_state.character_prompt:
        st.markdown("### Saved character profile")
        st.text_area("Copy or edit this profile", value=st.session_state.character_prompt, height=160, key="character_profile_display")
        if st.button("Clear character profile"):
            st.session_state.character_prompt = ""
            st.rerun()
        st.caption("The profile is kept for this browser session. Paste it into Image Generator's Character consistency field.")

# ---------- Storyboard ----------
elif page == "Storyboard":
    header("Storyboard Studio", "Turn a story idea into a sequence of visual scene prompts.")
    story = st.text_area("Your story", placeholder="Write a short story or describe what happens...", height=130)
    count = st.slider("Number of scenes", min_value=2, max_value=10, value=4)
    protagonist = st.text_input("Main character (optional)", placeholder="e.g. Sami, a young explorer in a yellow hoodie")
    if st.button("🧩 Build Storyboard", type="primary"):
        if not story.strip():
            st.warning("Write your story idea first.")
        else:
            scenes = []
            for i in range(count):
                scenes.append({
                    "title": f"Scene {i+1}",
                    "prompt": f"Create scene {i+1} of {count} for this cartoon story: {story}. "
                              f"Main character: {protagonist or 'the main character'}. "
                              "Keep character design consistent. Show a clear action, expressive body language and a readable environment."
                })
            st.session_state.storyboard = scenes
            st.success(f"{count} scene prompts prepared.")
    if st.session_state.storyboard:
        st.markdown("### Your scenes")
        for idx, scene in enumerate(st.session_state.storyboard):
            with st.expander(scene["title"], expanded=(idx == 0)):
                st.write(scene["prompt"])
                st.button("Send scene to Image Generator", key=f"scene_{idx}",
                          on_click=lambda p=scene["prompt"]: st.session_state.update({"prompt_prefill": p}))
        st.caption("Scene prompts are planning tools. Generate each image from Image Generator. This version does not render a finished video.")

# ---------- Gallery ----------
elif page == "My Gallery":
    header("My Gallery", "Your generated images in this session.")
    if not st.session_state.gallery:
        st.info("No images yet. Generate your first image in Image Generator.")
    else:
        st.write(f"**{len(st.session_state.gallery)} image(s) saved in this session**")
        cols = st.columns(2)
        for idx, img in enumerate(reversed(st.session_state.gallery)):
            with cols[idx % 2]:
                st.image(img, caption=f"Artwork {len(st.session_state.gallery)-idx}", use_container_width=True)
                st.download_button("⬇️ Download", image_bytes(img),
                                   file_name=f"cartoon-{len(st.session_state.gallery)-idx}.png",
                                   mime="image/png", key=f"gallery_dl_{idx}", use_container_width=True)
        if st.button("Clear gallery"):
            st.session_state.gallery = []
            st.rerun()

# ---------- Settings ----------
elif page == "Settings":
    header("Settings & API Connection", "Manage the connection used by the image generator.")
    st.markdown("### Cloudflare Workers AI")
    account, token = cloudflare_credentials()
    if account and token:
        st.success("Both API settings are present in Streamlit Secrets.")
        st.caption(f"Account ID detected: {account[:6]}…{account[-4:]}")
    else:
        st.warning("API credentials are not fully configured.")
    st.markdown("Add these values in Streamlit Community Cloud → your app → Settings → Secrets:")
    st.code('CLOUDFLARE_ACCOUNT_ID = "your_account_id"\nCLOUDFLARE_API_TOKEN = "your_api_token"', language="toml")
    st.warning("Never paste your API token into chat or GitHub. If a token has been exposed, revoke it and create a new one.")
    if st.button("🔌 Check API connection", type="primary"):
        if not account or not token:
            st.error("Missing Account ID or API Token in Secrets.")
        else:
            with st.spinner("Checking Cloudflare Workers AI access..."):
                try:
                    # A minimal real inference request also verifies that this model is available.
                    test_img = call_cloudflare("A simple colorful red apple, clean studio background, cartoon illustration")
                    st.session_state.api_status = "Connected"
                    st.success("Connection works: Cloudflare returned a test image.")
                    st.image(test_img, caption="API connection test", width=320)
                except Exception as error:
                    st.session_state.api_status = "Error"
                    st.error(str(error))
    st.divider()
    st.markdown("### About this version")
    st.write("This version generates still images and helps prepare characters and storyboards. It does not yet create or export a finished animated video.")

st.sidebar.divider()
st.sidebar.caption("AI Cartoon Studio PRO · Build 1.0")
