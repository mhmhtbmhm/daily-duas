"""
youtube_upload.py
ينشر فيديو كـ YouTube Short باستعمال OAuth2 Refresh Token (لا يحتاج تجديد يدوي).
add_to_playlist: اختياري ويحتاج أن يكون التوكن صادرًا بصلاحية https://www.googleapis.com/auth/youtube
"""
import os

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

YT_CLIENT_ID = os.environ.get("YT_CLIENT_ID")
YT_CLIENT_SECRET = os.environ.get("YT_CLIENT_SECRET")
YT_REFRESH_TOKEN = os.environ.get("YT_REFRESH_TOKEN")

TOKEN_URI = "https://oauth2.googleapis.com/token"


def get_youtube_client(scopes=("https://www.googleapis.com/auth/youtube.upload",)):
    """scopes=None: لا نطلب نطاقًا محددًا عند التجديد (يعمل بما مُنح للتوكن أصلًا)."""
    creds = Credentials(
        token=None,
        refresh_token=YT_REFRESH_TOKEN,
        token_uri=TOKEN_URI,
        client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET,
        scopes=list(scopes) if scopes else None,
    )
    return build("youtube", "v3", credentials=creds)


def upload_short(video_path, title, description, tags=None, privacy="public",
                 language=None, audio_language=None, made_for_kids=False):
    youtube = get_youtube_client()
    snippet = {
        "title": title,
        "description": description,
        "tags": tags or [],
        "categoryId": "22",  # People & Blogs
    }
    if language:
        snippet["defaultLanguage"] = language
    if audio_language:
        snippet["defaultAudioLanguage"] = audio_language
    body = {
        "snippet": snippet,
        "status": {
            "privacyStatus": privacy or "public",
            "selfDeclaredMadeForKids": bool(made_for_kids),
        },
    }
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
    return response


def add_to_playlist(video_id, playlist_id):
    """يضيف الفيديو لقائمة تشغيل. يرفع استثناءً إن كان التوكن بلا صلاحية youtube (يلتقطه publish.py ويتجاوزه)."""
    youtube = get_youtube_client(scopes=None)
    body = {"snippet": {"playlistId": playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": video_id}}}
    return youtube.playlistItems().insert(part="snippet", body=body).execute()


def set_thumbnail(video_id, image_path):
    """صورة مصغّرة مخصصة (تحتاج قناة موثّقة بالهاتف). يرفع استثناءً عند الفشل ويلتقطه publish.py."""
    youtube = get_youtube_client(scopes=None)
    media = MediaFileUpload(image_path, mimetype="image/jpeg")
    return youtube.thumbnails().set(videoId=video_id, media_body=media).execute()


def add_comment(video_id, text):
    """تعليق أول على الفيديو (يحتاج صلاحية youtube.force-ssl). لا يمكن تثبيته عبر الـ API، يُثبَّت يدويًا من الاستوديو."""
    youtube = get_youtube_client(scopes=None)
    body = {"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}}
    return youtube.commentThreads().insert(part="snippet", body=body).execute()
