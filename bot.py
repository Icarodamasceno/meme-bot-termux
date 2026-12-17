import os, re, json, hashlib, sqlite3, subprocess, base64, shutil, time, random
from pathlib import Path
import requests
from PIL import Image
from instagrapi import Client


def load_env():
    p = Path(".env")
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

PROVIDER = os.getenv("AI_PROVIDER", "opencode").lower()
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
OPENCODE_KEY = os.getenv("OPENCODE_API_KEY", "")
OPENCODE_MODEL = os.getenv("OPENCODE_MODEL", "mimo-v2.5-free")
OPENCODE_URL = os.getenv("OPENCODE_URL", "https://opencode.ai/zen/v1/chat/completions")
IG_USER = os.getenv("IG_USERNAME")
IG_PASS = os.getenv("IG_PASSWORD")
NICHO = os.getenv("NICHO", "memes e humor")
TOM = os.getenv("TOM", "descontraído, curto e engraçado")
DRY_RUN = os.getenv("DRY_RUN", "1") == "1"
MAX_POSTS = int(os.getenv("MAX_POSTS_PER_RUN", "1"))
MIN_DUR, MAX_DUR = 3, 90

if PROVIDER == "pollinations":
    OPENCODE_URL = "https://text.pollinations.ai/openai"
    OPENCODE_MODEL = os.getenv("POLLINATIONS_MODEL", "openai")
    OPENCODE_KEY = os.getenv("POLLINATIONS_API_KEY", "")
if PROVIDER == "opencode" and not OPENCODE_KEY:
    raise SystemExit("Faltou OPENCODE_API_KEY no .env (chave em opencode.ai/auth)")
if PROVIDER == "gemini" and not GEMINI_KEY:
    raise SystemExit("Faltou GEMINI_API_KEY no .env")

for d in ("inbox", "posted", "rejected", "tmp"):
    Path(d).mkdir(exist_ok=True)

db = sqlite3.connect("history.db")
db.execute("CREATE TABLE IF NOT EXISTS posted (sha TEXT PRIMARY KEY, ahash TEXT, ts TEXT DEFAULT CURRENT_TIMESTAMP)")

PROMPT = f"""Você é social media de uma conta de {NICHO}. Tom: {TOM}.
Analise os frames (em ordem cronológica) de um vídeo de meme.
Reprove (aprovado=false) se houver: nudez, violência gráfica, discurso de ódio, menores em situação imprópria, golpes, marca d'água ou @ de outra conta bem visível, ou vídeo ilegível/sem graça.
Responda SOMENTE um JSON: {{"aprovado": true/false, "motivo": "texto curto", "descricao": "o que acontece no vídeo", "legenda": "legenda em pt-BR com até 150 caracteres e no máximo 2 emojis", "hashtags": ["5 a 8 hashtags sem o símbolo #"]}}"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def extract_frames(path, dur):
    for f in Path("tmp").glob("f*.jpg"):
        f.unlink()
    fps = 3 / dur
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
         "-vf", f"fps={fps:.4f},scale=640:-2", "-frames:v", "3", "tmp/f%d.jpg"],
        check=True)
    return sorted(Path("tmp").glob("f*.jpg"))


def ahash(frame):
    img = Image.open(frame).convert("L").resize((8, 8))
    px = list(img.getdata())
    avg = sum(px) / 64
    return sum(1 << i for i, p in enumerate(px) if p > avg)


def is_dup(sha, h):
    if db.execute("SELECT 1 FROM posted WHERE sha=?", (sha,)).fetchone():
        return True
    for (x,) in db.execute("SELECT ahash FROM posted"):
        if bin(int(x, 16) ^ h).count("1") <= 6:
            return True
    return False


def _b64(f):
    return base64.b64encode(f.read_bytes()).decode()


def _send_opencode(frames):
    content = [{"type": "text", "text": PROMPT}]
    for f in frames:
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _b64(f)}})
    body = {"model": OPENCODE_MODEL, "messages": [{"role": "user", "content": content}]}
    headers = {"Authorization": f"Bearer {OPENCODE_KEY}"} if OPENCODE_KEY else {}
    r = requests.post(OPENCODE_URL, headers=headers, json=body, timeout=120)
    return r, lambda j: j["choices"][0]["message"]["content"]


def _send_gemini(frames):
    parts = [{"text": PROMPT}]
    for f in frames:
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": _b64(f)}})
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": parts}], "generationConfig": {"responseMimeType": "application/json"}}
    r = requests.post(url, headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=90)
    return r, lambda j: j["candidates"][0]["content"]["parts"][0]["text"]


DEFAULT_LEGENDAS = [
    "Isso aqui resume minha semana 😂",
    "Eu tentando entender como isso aconteceu 💀",
    "Marca aquele amigo que faria isso 😂",
    "Quem nunca? 🤣",
    "Não era pra ser engraçado, mas foi 😭",
]
DEFAULT_TAGS = ["memes", "meme", "humor", "engracado", "viral", "reels", "memesbrasil", "risadas", "comedia", "videoengracado"]


def offline_caption():
    p = Path("legendas.txt")
    legs = [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else DEFAULT_LEGENDAS
    tags = [t.strip().lstrip("#") for t in os.getenv("HASHTAGS", ",".join(DEFAULT_TAGS)).split(",") if t.strip()]
    return {"aprovado": True, "motivo": "", "descricao": "",
            "legenda": random.choice(legs), "hashtags": random.sample(tags, min(7, len(tags)))}


def analyze(frames):
    if PROVIDER == "nenhum":
        print("[AVISO] Modo sem IA: o vídeo NÃO é validado. Confira você mesmo.")
        return offline_caption()
    send = _send_gemini if PROVIDER == "gemini" else _send_opencode
    for i in range(4):
        r, get_text = send(frames)
        if r.status_code in (429, 503):
            print(f"IA ocupada ({r.status_code}), aguardando...")
            time.sleep(15 * (i + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Erro da IA {r.status_code}: {r.text[:300]}")
        txt = get_text(r.json())
        m = re.search(r"\{.*\}", txt, re.S)
        if not m:
            raise RuntimeError(f"Resposta sem JSON: {txt[:200]}")
        return json.loads(m.group(0))
    raise RuntimeError("IA indisponível ou limite gratuito atingido")


def build_caption(d):
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in d.get("hashtags", [])[:8])
    return f"{d['legenda'].strip()}\n\n{tags}".strip()


def prepare(path):
    out = Path("tmp/out.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-vf", "scale='min(720,iw)':-2",
         "-movflags", "+faststart", str(out)],
        check=True)
    return out


def ig_client():
    cl = Client()
    cl.delay_range = [2, 5]
    s = Path("session.json")
    if s.exists():
        cl.load_settings(s)
    cl.login(IG_USER, IG_PASS)
    cl.dump_settings(s)
    return cl


def reject(path, motivo):
    print(f"[REJEITADO] {path.name}: {motivo}")
    shutil.move(str(path), str(Path("rejected") / path.name))


def main():
    videos = sorted(p for p in Path("inbox").iterdir()
                    if p.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"))
    if not videos:
        print("inbox vazia")
        return
    cl, done = None, 0
    for v in videos:
        if done >= MAX_POSTS:
            break
        try:
            dur = duration(v)
            if not MIN_DUR <= dur <= MAX_DUR:
                reject(v, f"duração {dur:.0f}s fora do limite")
                continue
            sha = sha256(v)
            frames = extract_frames(v, dur)
            if not frames:
                reject(v, "sem frames")
                continue
            h = ahash(frames[len(frames) // 2])
            if is_dup(sha, h):
                reject(v, "duplicado")
                continue
            d = analyze(frames)
            if not d.get("aprovado"):
                reject(v, d.get("motivo", "reprovado pela IA"))
                continue
            caption = build_caption(d)
            print(f"[APROVADO] {v.name}\n{caption}\n")
            if DRY_RUN:
                print("[DRY_RUN] não postou")
                done += 1
                continue
            cl = cl or ig_client()
            out = prepare(v)
            cl.clip_upload(out, caption)
            db.execute("INSERT INTO posted (sha, ahash) VALUES (?, ?)", (sha, format(h, "016x")))
            db.commit()
            shutil.move(str(v), str(Path("posted") / v.name))
            print("[POSTADO]", v.name)
            done += 1
            time.sleep(random.randint(30, 90))
        except Exception as e:
            print(f"[ERRO] {v.name}: {e}")
            break


if __name__ == "__main__":
    main()
