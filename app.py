import base64, io, os, subprocess, tempfile
import requests, streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps
import imageio_ffmpeg
from gtts import gTTS

st.set_page_config(page_title="AI Cartoon Studio PRO",page_icon="🎬",layout="wide")
st.markdown("""
<style>
.stApp{background:radial-gradient(circle at 15% 0%,#202d52 0,#0b1020 42%,#090d18 100%);color:#f5f7ff}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#111a30,#0b1020);border-right:1px solid #263653}
.block-container{max-width:1250px;padding-top:2rem}
.hero{padding:26px 30px;border:1px solid #33476b;border-radius:22px;background:linear-gradient(120deg,#284270,#302052);margin-bottom:22px}
.hero h1{color:white;margin:0;font-size:2rem}.hero p{color:#d0daf0;margin:.4rem 0 0}
div.stButton>button,div.stDownloadButton>button{border-radius:11px;font-weight:700;min-height:2.6rem}
</style>
""",unsafe_allow_html=True)

def header(t,s): st.markdown(f'<div class="hero"><h1>{t}</h1><p>{s}</p></div>',unsafe_allow_html=True)
def creds(): return st.secrets.get("CLOUDFLARE_ACCOUNT_ID",""),st.secrets.get("CLOUDFLARE_API_TOKEN","")
def gen_image(prompt):
    aid,token=creds()
    if not aid or not token: raise RuntimeError("Cloudflare credentials missing in Streamlit Secrets.")
    url=f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    r=requests.post(url,headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"},json={"prompt":prompt},timeout=180)
    try: data=r.json()
    except Exception: data={"error":r.text}
    if not r.ok or data.get("success") is False: raise RuntimeError(f"Cloudflare API error {r.status_code}: {data}")
    encoded=data.get("result",{}).get("image")
    if not encoded: raise RuntimeError(f"No image returned: {data}")
    return Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB")
def png_bytes(im):
    b=io.BytesIO(); im.save(b,format="PNG"); return b.getvalue()
def font(size):
    p="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    try: return ImageFont.truetype(p,size)
    except: return ImageFont.load_default()

HF_SPACE_BASE = "https://cbensimon-wan2-2-fp8da-aoti-preview2.hf.space"
HF_NEGATIVE_PROMPT = (
    "色调艳丽, 过曝, 静态, 细节模糊不清, 字幕, 风格, 作品, 画作, 画面, 静止, 整体发灰, "
    "最差质量, 低质量, JPEG压缩残留, 丑陋的, 残缺的, 多余的手指, 画得不好的手部, "
    "画得不好的脸部, 畸形的, 毁容的, 形态畸形的肢体, 手指融合, 静止不动的画面, "
    "杂乱的背景, 三条腿, 背景人很多, 倒着走"
)

def animate_image_wan(image, prompt, duration=3.5, steps=6):
    """Generate a short image-to-video clip through the public NiftyVid Wan 2.2 HF Space."""
    image_bytes = png_bytes(image)
    if len(image_bytes) > 8 * 1024 * 1024:
        raise RuntimeError("الصورة كبيرة بزاف؛ جرّب صورة أصغر من 8MB.")
    upload = requests.post(
        f"{HF_SPACE_BASE}/gradio_api/upload",
        files={"files": ("scene.png", image_bytes, "image/png")},
        timeout=180,
    )
    if not upload.ok:
        raise RuntimeError(f"فشل رفع الصورة إلى خدمة Wan 2.2 ({upload.status_code}). جرّب من جديد لاحقاً.")
    paths = upload.json()
    if not isinstance(paths, list) or not paths:
        raise RuntimeError("خدمة Wan 2.2 رجّعت مسار صورة غير مفهوم.")
    image_path = paths[0]
    input_image = {
        "path": image_path,
        "url": f"{HF_SPACE_BASE}/gradio_api/file={image_path}",
        "orig_name": "scene.png", "size": None, "mime_type": "image/png",
        "meta": {"_type": "gradio.FileData"},
    }
    data = [
        input_image, None, prompt.strip() or "smooth cinematic motion, subtle character movement",
        max(1, min(12, int(steps))), HF_NEGATIVE_PROMPT,
        max(0.5, min(4.5, float(duration))), 1, 1, 42, True, 6,
        "UniPCMultistep", 3.0, 16, False, True,
    ]
    submit = requests.post(
        f"{HF_SPACE_BASE}/gradio_api/call/generate_video",
        json={"data": data}, timeout=180,
    )
    if not submit.ok:
        raise RuntimeError(f"تعذر إرسال طلب التحريك ({submit.status_code}). قد تكون الخدمة مشغولة.")
    event_id = submit.json().get("event_id")
    if not event_id:
        raise RuntimeError("خدمة التحريك لم ترجع رقم المهمة.")
    result = requests.get(
        f"{HF_SPACE_BASE}/gradio_api/call/generate_video/{event_id}",
        headers={"Accept": "text/event-stream"}, stream=True, timeout=(30, 600),
    )
    if not result.ok:
        raise RuntimeError(f"تعذر جلب نتيجة التحريك ({result.status_code}).")
    event_name, data_lines = "message", []
    payload = None
    for raw_line in result.iter_lines(decode_unicode=True):
        if raw_line is None: continue
        line = raw_line.strip()
        if not line:
            if event_name == "complete" and data_lines:
                import json
                payload = json.loads("\n".join(data_lines))
                break
            if event_name == "error" and data_lines:
                raise RuntimeError("Wan 2.2: " + " ".join(data_lines)[:500])
            event_name, data_lines = "message", []
            continue
        if line.startswith("event:"): event_name = line[6:].strip()
        elif line.startswith("data:"): data_lines.append(line[5:].strip())
    if payload is None:
        raise RuntimeError("انقطع الاتصال قبل ما يكمل الفيديو. جرّب مدة أقصر أو أعد المحاولة.")
    first = payload[0] if isinstance(payload, list) and payload else None
    if isinstance(first, dict): video_url = first.get("url") or (f"{HF_SPACE_BASE}/gradio_api/file={first['path']}" if first.get("path") else None)
    elif isinstance(first, str): video_url = f"{HF_SPACE_BASE}/gradio_api/file={first}"
    else: video_url = None
    if not video_url: raise RuntimeError("اكتمل التوليد لكن رابط الفيديو غير موجود.")
    video_response = requests.get(video_url, timeout=180)
    video_response.raise_for_status()
    return video_response.content

def combine_animated_clips(clips, narration, lang, music_bytes):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.TemporaryDirectory() as td:
        paths=[]
        for i, clip in enumerate(clips):
            cp=os.path.join(td, f"clip_{i:02d}.mp4")
            with open(cp,"wb") as f: f.write(clip)
            paths.append(cp)
        list_path=os.path.join(td,"clips.txt")
        with open(list_path,"w",encoding="utf-8") as f:
            for cp in paths: f.write("file '"+cp.replace("'", "'\\''")+"'\n")
        silent=os.path.join(td,"joined.mp4")
        joined=subprocess.run([ff,"-y","-f","concat","-safe","0","-i",list_path,"-c","copy",silent],capture_output=True)
        if joined.returncode:
            raise RuntimeError("تعذر دمج المقاطع: "+joined.stderr.decode("utf-8","ignore")[-900:])
        audio=None; mp=None
        if narration.strip():
            audio=os.path.join(td,"voice.mp3"); gTTS(text=narration,lang=lang).save(audio)
        if music_bytes:
            mp=os.path.join(td,"music.mp3")
            with open(mp,"wb") as f: f.write(music_bytes)
        if not audio and not mp:
            with open(silent,"rb") as f: return f.read()
        final=os.path.join(td,"final.mp4")
        if audio and mp:
            args=["-i",silent,"-i",audio,"-stream_loop","-1","-i",mp,"-filter_complex","[1:a]volume=1.0[v];[2:a]volume=0.12[m];[v][m]amix=inputs=2:duration=first[a]","-map","0:v","-map","[a]","-c:v","copy","-c:a","aac","-shortest",final]
        elif audio:
            args=["-i",silent,"-i",audio,"-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-shortest",final]
        else:
            args=["-i",silent,"-stream_loop","-1","-i",mp,"-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-shortest",final]
        subprocess.run([ff,"-y"]+args,check=True,capture_output=True)
        with open(final,"rb") as f: return f.read()

def render_video(images,captions,narration,lang,music_bytes,seconds):
    W,H,FPS=720,1280,20
    ff=imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.TemporaryDirectory() as td:
        silent=os.path.join(td,"silent.mp4")
        cmd=[ff,"-y","-f","rawvideo","-vcodec","rawvideo","-pix_fmt","rgb24","-s",f"{W}x{H}","-r",str(FPS),"-i","-","-an","-c:v","libx264","-preset","ultrafast","-pix_fmt","yuv420p",silent]
        p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        for idx,im in enumerate(images):
            fitted=ImageOps.fit(im.convert("RGB"),(W,H),method=Image.Resampling.LANCZOS)
            for n in range(seconds*FPS):
                z=1+0.08*n/max(1,seconds*FPS-1)
                nw,nh=int(W*z),int(H*z)
                big=fitted.resize((nw,nh),Image.Resampling.LANCZOS)
                x,y=(nw-W)//2,(nh-H)//2
                frame=big.crop((x,y,x+W,y+H))
                if idx and n<10:
                    prev=ImageOps.fit(images[idx-1].convert("RGB"),(W,H),method=Image.Resampling.LANCZOS)
                    frame=Image.blend(prev,frame,n/10)
                cap=(captions[idx] or "").strip()
                if cap:
                    d=ImageDraw.Draw(frame,"RGBA"); ft=font(32)
                    # simple word wrapping for Latin text; Arabic may render according to installed font support
                    words=cap.split(); lines=[]; line=""
                    for word in words:
                        test=(line+" "+word).strip()
                        if d.textbbox((0,0),test,font=ft)[2] < W-70: line=test
                        else:
                            if line: lines.append(line)
                            line=word
                    if line: lines.append(line)
                    lines=lines[:3]; bh=58*len(lines)+24; top=H-bh-70
                    d.rounded_rectangle((28,top,W-28,top+bh),radius=18,fill=(5,10,22,195))
                    for j,line in enumerate(lines):
                        bb=d.textbbox((0,0),line,font=ft); tw=bb[2]-bb[0]
                        d.text(((W-tw)//2,top+10+j*58),line,font=ft,fill="white")
                p.stdin.write(frame.tobytes())
        p.stdin.close(); _,err=p.communicate()
        if p.returncode: raise RuntimeError(err.decode("utf-8","ignore")[-1500:])
        audio=None
        if narration.strip():
            audio=os.path.join(td,"voice.mp3"); gTTS(text=narration,lang=lang).save(audio)
        if music_bytes:
            mp=os.path.join(td,"music.mp3")
            with open(mp,"wb") as f:f.write(music_bytes)
        final=os.path.join(td,"final.mp4")
        if audio and music_bytes:
            args=["-i",silent,"-i",audio,"-stream_loop","-1","-i",mp,"-filter_complex","[1:a]volume=1.0[v];[2:a]volume=0.12[m];[v][m]amix=inputs=2:duration=first[a]","-map","0:v","-map","[a]","-c:v","copy","-c:a","aac","-shortest",final]
        elif audio:
            args=["-i",silent,"-i",audio,"-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-shortest",final]
        elif music_bytes:
            args=["-i",silent,"-stream_loop","-1","-i",mp,"-map","0:v","-map","1:a","-c:v","copy","-c:a","aac","-shortest",final]
        else:
            with open(silent,"rb") as f:return f.read()
        subprocess.run([ff,"-y"]+args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        with open(final,"rb") as f:return f.read()

for k,v in {"gallery":[],"scenes":[],"character":"","video":None}.items():
    if k not in st.session_state: st.session_state[k]=v

st.sidebar.title("🎬 AI Cartoon Studio PRO")
page=st.sidebar.radio("WORKSPACE",["Dashboard","Video Studio","Image Generator","Character Lab","Storyboard","My Gallery","Settings"])
st.sidebar.caption("Cloudflare Workers AI · FLUX Schnell")

if page=="Dashboard":
    header("Create. Imagine. Tell stories.","Your cartoon creation workspace.")
    a,b,c=st.columns(3);a.metric("Saved images",len(st.session_state.gallery));b.metric("Video scenes",len(st.session_state.scenes));c.metric("Export format","MP4")
    st.info("Video Studio now builds a vertical MP4 from generated scene images, with camera movement, captions, optional narration and music.")
    st.warning("This first version animates still images with camera movement and transitions; it does not yet create full AI character-body animation.")

elif page=="Video Studio":
    header("🎞️ Video Studio","Build a short cartoon video from AI-generated scenes.")
    story=st.text_area("Describe your story",placeholder="A young boy discovers a mysterious glowing door in the forest...",height=100)
    count=st.slider("Number of scenes",2,6,3)
    if st.button("Create scene plan",type="primary"):
        if not story.strip(): st.warning("Write your story idea first.")
        else:
            st.session_state.scenes=[{"caption":f"Scene {i+1}","prompt":f"Professional vertical 2D cartoon illustration, scene {i+1} of {count}: {story}. Keep characters consistent, cinematic composition, detailed background, no text, vertical 9:16."} for i in range(count)]
            st.session_state.video=None; st.success("Scene plan created.")
    if st.session_state.scenes:
        st.info("AI animation uses the public Wan 2.2 shared GPU (no API key). It is free but queued and may be temporarily unavailable. Start with 2 scenes; each animated clip is about 3.5 seconds.")
        st.markdown("### Generate an image for every scene")
        for i,s in enumerate(st.session_state.scenes):
            with st.expander(s["caption"],expanded=(i==0)):
                s["prompt"]=st.text_area("Scene image prompt",s["prompt"],key=f"vp{i}",height=90)
                s["caption"]=st.text_input("Subtitle",s["caption"],key=f"vc{i}")
                if st.button(f"Generate scene {i+1}",key=f"vg{i}"):
                    with st.spinner("Generating scene..."):
                        try:s["image"]=gen_image(s["prompt"]);st.success("Image ready.")
                        except Exception as e:st.error(str(e))
                if s.get("image"):
                    st.image(s["image"],use_container_width=True)
                    default_motion = "The character moves naturally, blinks, smiles and gestures gently. Smooth cinematic tracking camera, subtle background motion, stable face and clothing, fluid 2D cartoon animation, no cuts."
                    s["motion_prompt"] = st.text_area("Motion and camera prompt", s.get("motion_prompt", default_motion), key=f"motion{i}", height=100)
                    if st.button(f"🎞️ Animate scene {i+1} (Wan 2.2)", key=f"animate{i}"):
                        with st.spinner("Wan 2.2 is generating this animated clip. The free GPU may queue for 1–3 minutes..."):
                            try:
                                s["clip"] = animate_image_wan(s["image"], s["motion_prompt"], duration=3.5, steps=6)
                                st.success("Animated clip ready!")
                            except Exception as e:
                                st.error(f"Animation failed: {e}")
                    if s.get("clip"):
                        st.video(s["clip"])
                        st.download_button("Download animated scene", s["clip"], f"scene-{i+1}.mp4", "video/mp4", key=f"clipdl{i}")
        ready=[s for s in st.session_state.scenes if s.get("image")]
        animated=[s for s in st.session_state.scenes if s.get("clip")]
        st.caption(f"{len(animated)} / {len(st.session_state.scenes)} scenes animated.")
        st.caption(f"{len(ready)} / {len(st.session_state.scenes)} scene images ready.")
        st.markdown("### Voice and music")
        narration=st.text_area("Narration text (optional)",placeholder="Write what the narrator should say...",height=90)
        language=st.selectbox("Narration language",["Arabic","French","English","Spanish"])
        lang={"Arabic":"ar","French":"fr","English":"en","Spanish":"es"}[language]
        music=st.file_uploader("Background music (optional MP3)",type=["mp3"])
        seconds=st.slider("Seconds per scene",2,7,4)
        if st.button("✨ Create FULLY ANIMATED MP4", type="primary", use_container_width=True):
            if len(animated) != len(st.session_state.scenes):
                st.warning("Animate every scene first. Each scene needs its own Wan 2.2 clip.")
            else:
                with st.spinner("Combining animated scenes and audio..."):
                    try:
                        st.session_state.video = combine_animated_clips([s["clip"] for s in st.session_state.scenes], narration, lang, music.getvalue() if music else None)
                        st.success("Your fully animated video is ready!")
                    except Exception as e: st.error(f"Animated video assembly failed: {e}")
        if st.button("🎬 Create MP4 from still images (fallback)",type="secondary",use_container_width=True):
            if len(ready)<2:st.warning("Generate at least two scene images first.")
            else:
                with st.spinner("Rendering video. Please wait..."):
                    try:
                        st.session_state.video=render_video([s["image"] for s in ready],[s.get("caption","") for s in ready],narration,lang,music.getvalue() if music else None,seconds)
                        st.success("Your video is ready!")
                    except Exception as e:st.error(f"Video creation failed: {e}")
        if st.session_state.video:
            st.video(st.session_state.video)
            st.download_button("⬇️ Download MP4",st.session_state.video,"ai-cartoon-video.mp4","video/mp4",use_container_width=True)

elif page=="Image Generator":
    header("AI Image Generator","Create individual cartoon images.")
    prompt=st.text_area("Image description",placeholder="A cute cartoon boy in a magical forest...",height=130)
    style=st.selectbox("Art style",["Minimalist 2D cartoon","Detailed 2D animation","3D family animation","Anime illustration","Comic book illustration"])
    ratio=st.selectbox("Composition",["Vertical 9:16","Square 1:1","Landscape 16:9"])
    if st.button("✨ Generate Image",type="primary"):
        if not prompt.strip():st.warning("Write an image description first.")
        else:
            with st.spinner("Generating image..."):
                try:
                    im=gen_image(f"{prompt}. Style: {style}. Composition: {ratio}. High quality, no text.")
                    st.session_state.gallery.append(im);st.session_state.latest=im;st.success("Image ready.")
                except Exception as e:st.error(str(e))
    if st.session_state.get("latest"):
        st.image(st.session_state.latest,use_container_width=True)
        st.download_button("Download PNG",png_bytes(st.session_state.latest),"cartoon.png","image/png")

elif page=="Character Lab":
    header("Character Lab","Create a reusable character description.")
    name=st.text_input("Character name");appearance=st.text_area("Appearance",height=100,placeholder="Face, hair, clothes, colors...")
    personality=st.text_input("Personality")
    if st.button("Build character profile"):
        if not appearance.strip():st.warning("Describe the character first.")
        else:
            st.session_state.character=f"Original cartoon character {name or 'unnamed'}. Appearance: {appearance}. Personality: {personality}. Keep the same face, clothes, proportions and identity in every scene."
            st.success("Character profile saved for this session.")
    if st.session_state.character:st.text_area("Character profile",st.session_state.character,height=120)

elif page=="Storyboard":
    header("Storyboard","Prepare scene prompts from a story.")
    story=st.text_area("Story idea",height=120);n=st.slider("Scenes",2,8,4)
    if st.button("Prepare storyboard"):
        if not story.strip():st.warning("Write a story first.")
        else:
            st.session_state.scenes=[{"caption":f"Scene {i+1}","prompt":f"Scene {i+1}: {story}. Vertical 2D cartoon, consistent characters."} for i in range(n)]
            st.success("Storyboard prepared. Continue in Video Studio.")

elif page=="My Gallery":
    header("My Gallery","Images created in this session.")
    if not st.session_state.gallery:st.info("Your gallery is empty.")
    else:
        cols=st.columns(2)
        for i,im in enumerate(reversed(st.session_state.gallery)):
            with cols[i%2]:
                st.image(im,use_container_width=True)
                st.download_button("Download PNG",png_bytes(im),f"cartoon-{i+1}.png","image/png",key=f"dl{i}")

elif page=="Settings":
    header("Settings & API","Check your Cloudflare connection.")
    aid,token=creds()
    if aid and token:st.success("Cloudflare credentials found in Streamlit Secrets.")
    else:st.error("API credentials missing.")
    st.code('CLOUDFLARE_ACCOUNT_ID = "your_account_id"\nCLOUDFLARE_API_TOKEN = "your_api_token"',language="toml")
    st.warning("Never share your API token or put it in GitHub.")
    if st.button("Check API connection"):
        try:
            with st.spinner("Testing API..."):im=gen_image("A simple red apple, clean cartoon illustration")
            st.success("API connection works.");st.image(im,width=300)
        except Exception as e:st.error(str(e))
