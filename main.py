import os
import re
from typing import Optional
from fastapi import FastAPI, HTTPException, Query, Header
from fastapi.responses import HTMLResponse
from youtube_transcript_api import YouTubeTranscriptApi
import yt_dlp

app = FastAPI(
    title="YouTube Transcript & Metadata API",
    description="Extracts clean transcripts, timestamps, and metadata from YouTube videos.",
    version="1.0.0",
)

RAPIDAPI_PROXY_SECRET = os.getenv("RAPIDAPI_PROXY_SECRET", "")

def extract_video_id(url_or_id: str) -> str:
    pattern = r"(?:v=|\/|youtu\.be\/)([0-9A-Za-z_-]{11})"
    match = re.search(pattern, url_or_id)
    if match:
        return match.group(1)
    if len(url_or_id.strip()) == 11:
        return url_or_id.strip()
    raise ValueError("Invalid YouTube URL or Video ID")

def format_timestamp(seconds: float) -> str:
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"

@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>YouTube Transcript Extractor</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body { font-family: system-ui, sans-serif; max-width: 720px; margin: 50px auto; padding: 0 20px; background: #0f172a; color: #f8fafc; }
            h1 { font-size: 1.8rem; margin-bottom: 0.3rem; }
            p { color: #94a3b8; margin-bottom: 1.5rem; }
            .box { display: flex; gap: 10px; margin-bottom: 20px; }
            input { flex: 1; padding: 12px; border-radius: 8px; border: 1px solid #334155; background: #1e293b; color: white; font-size: 1rem; }
            button { padding: 12px 20px; border-radius: 8px; border: none; background: #3b82f6; color: white; font-weight: bold; cursor: pointer; font-size: 1rem; }
            button:hover { background: #2563eb; }
            #status { color: #38bdf8; margin-bottom: 10px; }
            #meta { background: #1e293b; padding: 14px; border-radius: 8px; margin-bottom: 14px; display: none; }
            textarea { width: 100%; height: 280px; padding: 14px; border-radius: 8px; border: 1px solid #334155; background: #1e293b; color: #e2e8f0; font-size: 0.95rem; line-height: 1.5; box-sizing: border-box; }
        </style>
    </head>
    <body>
        <h1>YouTube Transcript Extractor</h1>
        <p>Paste any captioned YouTube video URL to extract clean AI-ready text and metadata.</p>
        <div class="box">
            <input id="url" type="text" placeholder="https://youtube.com..." />
            <button onclick="fetchTranscript()">Extract</button>
        </div>
        <div id="status"></div>
        <div id="meta"></div>
        <textarea id="output" placeholder="Transcript will appear here..."></textarea>

        <script>
            async function fetchTranscript() {
                const url = document.getElementById('url').value.trim();
                const status = document.getElementById('status');
                const meta = document.getElementById('meta');
                const output = document.getElementById('output');
                if (!url) return;

                status.textContent = "Extracting transcript...";
                meta.style.display = "none";
                output.value = "";

                try {
                    const res = await fetch(`/transcript?url=${encodeURIComponent(url)}`);
                    const data = await res.json();
                    if (!res.ok) {
                        status.textContent = "Error: " + (data.detail || "Failed");
                        return;
                    }
                    status.textContent = `Done! (${data.word_count} words | Language: ${data.language})`;
                    if (data.metadata && data.metadata.title) {
                        meta.style.display = "block";
                        meta.innerHTML = `<strong>${data.metadata.title}</strong><br><small>Channel: ${data.metadata.channel || 'N/A'} | Views: ${data.metadata.view_count || 'N/A'}</small>`;
                    }
                    output.value = data.full_text;
                } catch (err) {
                    status.textContent = "Network error.";
                }
            }
        </script>
    </body>
    </html>
    """

@app.get("/transcript")
def get_transcript(
    url: str = Query(..., description="YouTube video URL or 11-character ID"),
    lang: str = Query("en", description="Preferred language code (e.g., en, el, es)"),
    include_metadata: bool = Query(True, description="Include video title, channel, and views"),
    x_rapidapi_proxy_secret: Optional[str] = Header(default=None),
):
    if RAPIDAPI_PROXY_SECRET and x_rapidapi_proxy_secret != RAPIDAPI_PROXY_SECRET:
        raise HTTPException(status_code=403, detail="Unauthorized direct access")

    try:
        video_id = extract_video_id(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        ytt_api = YouTubeTranscriptApi()
        transcript_list = ytt_api.list(video_id)
        try:
            transcript = transcript_list.find_transcript([lang])
        except Exception:
            transcript = next(iter(transcript_list))
        
        raw_segments = transcript.fetch()
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Transcript unavailable: {str(e)}")

    segments = [
        {
            "start_seconds": round(item.start, 2),
            "timestamp": format_timestamp(item.start),
            "duration": round(item.duration, 2),
            "text": item.text.replace("\n", " ").strip(),
        }
        for item in raw_segments
    ]

    full_text = " ".join(seg["text"] for seg in segments)

    response = {
        "video_id": video_id,
        "language": transcript.language_code,
        "is_generated": transcript.is_generated,
        "word_count": len(full_text.split()),
        "full_text": full_text,
        "segments": segments,
    }

    if include_metadata:
        ydl_opts = {"quiet": True, "skip_download": True, "no_warnings": True}
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"https://youtube.com{video_id}", download=False)
                response["metadata"] = {
                    "title": info.get("title"),
                    "channel": info.get("uploader"),
                    "duration_seconds": info.get("duration"),
                    "view_count": info.get("view_count"),
                    "upload_date": info.get("upload_date"),
                }
        except Exception:
            response["metadata"] = None

    return response
