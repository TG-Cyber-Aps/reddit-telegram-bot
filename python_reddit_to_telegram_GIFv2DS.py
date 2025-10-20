import praw
import requests
import json
import os
import re
import time
from bs4 import BeautifulSoup

# === CONFIGURATION ===
import os
REDDIT_CLIENT_ID = os.environ.get('REDDIT_CLIENT_ID')
REDDIT_CLIENT_SECRET = os.environ.get('REDDIT_CLIENT_SECRET')
REDDIT_USERNAME = os.environ.get('REDDIT_USERNAME')
REDDIT_PASSWORD = os.environ.get('REDDIT_PASSWORD')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID')

# Add validation to check if variables are set
required_vars = {
    'REDDIT_CLIENT_ID': REDDIT_CLIENT_ID,
    'REDDIT_CLIENT_SECRET': REDDIT_CLIENT_SECRET,
    'REDDIT_USERNAME': REDDIT_USERNAME,
    'REDDIT_PASSWORD': REDDIT_PASSWORD,
    'TELEGRAM_BOT_TOKEN': TELEGRAM_BOT_TOKEN,
    'TELEGRAM_CHAT_ID': TELEGRAM_CHAT_ID
}

missing_vars = [var for var, value in required_vars.items() if not value]
if missing_vars:
    raise Exception(f"Missing environment variables: {', '.join(missing_vars)}")

# === INIT REDDIT ===
reddit = praw.Reddit(
    client_id=REDDIT_CLIENT_ID,
    client_secret=REDDIT_CLIENT_SECRET,
    username=REDDIT_USERNAME,
    password=REDDIT_PASSWORD,
    user_agent='reddit-upvote-sync-bot'
)

# === TRACK SENT POSTS ===
SENT_LOG = 'sent_posts.json'
if os.path.exists(SENT_LOG):
    with open(SENT_LOG, 'r') as f:
        sent_posts = set(json.load(f))
else:
    sent_posts = set()

def save_sent(post_id):
    sent_posts.add(post_id)
    with open(SENT_LOG, 'w') as f:
        json.dump(list(sent_posts), f)

# === REDGIFS VIDEO EXTRACTOR ===
def extract_redgifs_mp4(url):
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        
        print(f"🔗 Fetching RedGIFs page: {url}")
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code != 200:
            print(f"❌ Failed to load RedGIFs page: {response.status_code}")
            return None

        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Method 1: Look for the video source tag
        video_tag = soup.find('video')
        if video_tag:
            source_tags = video_tag.find_all('source')
            for source in source_tags:
                src = source.get('src')
                if src and '.mp4' in src:
                    if src.startswith('//'):
                        src = 'https:' + src
                    print(f"✅ Found MP4 via video tag: {src}")
                    return src
        
        # Method 2: Look for meta tags
        meta_tag = soup.find('meta', property='og:video')
        if meta_tag and meta_tag.get('content'):
            mp4_url = meta_tag['content']
            if mp4_url.startswith('//'):
                mp4_url = 'https:' + mp4_url
            print(f"✅ Found MP4 via meta tag: {mp4_url}")
            return mp4_url
            
        print("❌ Could not find video URL using any method")
        
    except Exception as e:
        print(f"❌ RedGIFs extraction failed: {e}")
    
    return None

# === DOWNLOAD VIDEO LOCALLY ===
def download_video(url, filename='temp_video.mp4'):
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Referer': 'https://www.redgifs.com/',
        }
        
        print(f"📥 Downloading video: {url}")
        response = requests.get(url, headers=headers, stream=True, timeout=30)
        if response.status_code == 200:
            # Check file size (Telegram has limits)
            content_length = response.headers.get('content-length')
            if content_length:
                file_size = int(content_length)
                print(f"📊 File size: {file_size / 1024 / 1024:.2f}MB")
                if file_size > 50 * 1024 * 1024:  # 50MB limit
                    print(f"❌ Video too large: {file_size / 1024 / 1024:.2f}MB")
                    return None
                
            with open(filename, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            print(f"✅ Video downloaded: {filename}")
            return filename
        else:
            print(f"❌ Download failed: {response.status_code}")
    except Exception as e:
        print(f"❌ Video download failed: {e}")
    return None

# === DOWNLOAD IMAGE LOCALLY ===
def download_image(url, filename='temp_image.jpg'):
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        print(f"📥 Downloading image: {url}")
        response = requests.get(url, headers=headers, stream=True, timeout=20)
        if response.status_code == 200:
            with open(filename, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            print(f"✅ Image downloaded: {filename}")
            return filename
        else:
            print(f"❌ Image download failed: {response.status_code}")
    except Exception as e:
        print(f"❌ Image download failed: {e}")
    return None

# === SEND IMAGE TO TELEGRAM ===
def send_image_to_telegram(image_path, caption, post):
    """Send image with retry logic and different methods"""
    max_retries = 2
    
    for attempt in range(max_retries):
        try:
            # Check file size
            file_size = os.path.getsize(image_path)
            print(f"📊 File size: {file_size / 1024:.2f}KB")
            
            # For GIFs larger than 5MB, always send as document
            if image_path.endswith('.gif') and file_size > 5 * 1024 * 1024:
                print("📁 Large GIF detected, sending as document")
                with open(image_path, 'rb') as f:
                    files = {'document': f}
                    payload = {
                        'chat_id': TELEGRAM_CHAT_ID,
                        'caption': caption
                    }
                    endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendDocument"
                    response = requests.post(endpoint, data=payload, files=files, timeout=60)
            else:
                # Try sending as photo first (with longer timeout)
                with open(image_path, 'rb') as f:
                    files = {'photo': f}
                    payload = {
                        'chat_id': TELEGRAM_CHAT_ID,
                        'caption': caption
                    }
                    endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
                    response = requests.post(endpoint, data=payload, files=files, timeout=60)
            
            if response.status_code == 200:
                print(f"✅ Sent image: {post.title}")
                return True
            else:
                print(f"❌ Attempt {attempt + 1} failed: {response.text}")
                if attempt < max_retries - 1:
                    print("🔄 Retrying...")
                    time.sleep(2)
                    
        except requests.exceptions.Timeout:
            print(f"❌ Attempt {attempt + 1} timed out")
            if attempt < max_retries - 1:
                print("🔄 Retrying with longer timeout...")
                time.sleep(3)
        except Exception as e:
            print(f"❌ Attempt {attempt + 1} error: {e}")
            if attempt < max_retries - 1:
                print("🔄 Retrying...")
                time.sleep(2)
    
    return False

# === SEND TO TELEGRAM ===
def send_to_telegram(post):
    if post.id in sent_posts:
        print(f"🗨️ Skipped (already sent): {post.title}")
        return

    link = f"https://reddit.com{post.permalink}"
    print(f"📨 Processing: {post.title}")

    # === HANDLE REDDIT GALLERY ===
    if hasattr(post, 'is_gallery') and post.is_gallery:
        print(f"🖼️ Gallery detected: {post.title}")
        media_items = []
        if hasattr(post, 'media_metadata'):
            for item in post.media_metadata.values():
                if item['status'] == 'valid':
                    img_url = item['s']['u'].replace('&amp;', '&')
                    media_items.append(img_url)

        media_group = []
        file_refs = []

        for i, img_url in enumerate(media_items[:10]):
            print(f"📷 Downloading gallery image {i+1}/{len(media_items)}")
            image_file = download_image(img_url, filename=f'temp_image_{i}.jpg')
            if image_file:
                f = open(image_file, 'rb')
                file_refs.append((f, image_file))
                media_group.append({
                    'type': 'photo',
                    'media': f'attach://{image_file}',
                    'caption': f"{post.title}\n{link}" if i == 0 else ''
                })

        if media_group:
            endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMediaGroup"
            payload = {
                'chat_id': TELEGRAM_CHAT_ID,
                'media': json.dumps(media_group)
            }
            files = {img['media'][9:]: f for img, (f, _) in zip(media_group, file_refs)}
            
            try:
                response = requests.post(endpoint, data=payload, files=files, timeout=90)
                if response.status_code == 200:
                    print(f"✅ Sent gallery group: {post.title}")
                    save_sent(post.id)
                else:
                    print(f"❌ Failed gallery group: {post.title} ({response.text})")
            except Exception as e:
                print(f"❌ Error sending gallery: {e}")
            finally:
                # Clean up files
                for f, path in file_refs:
                    try:
                        f.close()
                        if os.path.exists(path):
                            os.remove(path)
                    except:
                        pass
        return

    # === HANDLE REDGIFS ===
    if "redgifs.com" in post.url:
        print(f"🎬 RedGIFs detected: {post.url}")
        mp4_url = extract_redgifs_mp4(post.url)
        if mp4_url:
            print(f"📹 Found video URL: {mp4_url}")
            video_file = download_video(mp4_url)
            if video_file:
                try:
                    with open(video_file, 'rb') as f:
                        files = {'video': f}
                        payload = {
                            'chat_id': TELEGRAM_CHAT_ID,
                            'caption': f"{post.title}\n{link}",
                            'supports_streaming': True
                        }
                        endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo"
                        response = requests.post(endpoint, data=payload, files=files, timeout=90)
                    
                    if response.status_code == 200:
                        print(f"✅ Sent RedGIFs video: {post.title}")
                        save_sent(post.id)
                    else:
                        print(f"❌ Failed to send RedGIFs video: {post.title} ({response.text})")
                        
                except Exception as e:
                    print(f"❌ Error sending video: {e}")
                finally:
                    # Clean up the file
                    if os.path.exists(video_file):
                        os.remove(video_file)
            else:
                print(f"❌ Failed to download RedGIFs video: {post.title}")
                send_fallback_message(post, link)
        else:
            print(f"❌ Could not extract RedGIFs URL: {post.title}")
            send_fallback_message(post, link)
        return

    # === HANDLE IMAGES AND GIFs ===
    elif post.url.endswith(('.jpg', '.jpeg', '.png', '.gif')):
        print(f"🖼️ Image/GIF detected: {post.url}")
        
        # Determine file extension
        if post.url.endswith('.gif'):
            image_file = download_image(post.url, 'temp_image.gif')
        else:
            image_file = download_image(post.url, 'temp_image.jpg')
            
        if image_file:
            try:
                caption = f"{post.title}\n{link}"
                success = send_image_to_telegram(image_file, caption, post)
                
                if success:
                    save_sent(post.id)
                else:
                    print(f"❌ All attempts failed for image: {post.title}")
                    # Try sending as URL instead
                    print("🔄 Trying to send as URL...")
                    send_direct_url_message(post, link)
                    
            except Exception as e:
                print(f"❌ Unexpected error sending image: {e}")
                send_fallback_message(post, link)
            finally:
                if os.path.exists(image_file):
                    os.remove(image_file)
        else:
            print(f"❌ Failed to download image: {post.title}")
            send_fallback_message(post, link)
        return

    # === HANDLE DIRECT VIDEO ===
    elif post.url.endswith(('.mp4', '.mov', '.webm')):
        print(f"🎥 Direct video detected: {post.url}")
        endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo"
        payload = {
            'chat_id': TELEGRAM_CHAT_ID,
            'video': post.url,
            'caption': f"{post.title}\n{link}"
        }
        send_telegram_request(endpoint, payload, post)

    # === FALLBACK TO TEXT ===
    else:
        print(f"📝 Text fallback: {post.url}")
        send_fallback_message(post, link)

def send_direct_url_message(post, link):
    """Send message with direct image URL"""
    endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': TELEGRAM_CHAT_ID,
        'text': f"{post.title}\n\n📷 Image: {post.url}\n🔗 Post: {link}",
        'disable_web_page_preview': False
    }
    send_telegram_request(endpoint, payload, post)

def send_fallback_message(post, link):
    """Send fallback text message"""
    endpoint = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': TELEGRAM_CHAT_ID,
        'text': f"{post.title}\n{post.url}\n{link}"
    }
    send_telegram_request(endpoint, payload, post)

def send_telegram_request(endpoint, payload, post):
    """Generic function to send Telegram requests"""
    try:
        response = requests.post(endpoint, data=payload, timeout=30)
        if response.status_code == 200:
            print(f"✅ Sent: {post.title}")
            save_sent(post.id)
        else:
            print(f"❌ Failed: {post.title} ({response.text})")
    except Exception as e:
        print(f"❌ Request error: {e}")

# === MAIN LOOP ===
def sync_upvoted(limit=10):
    print("🔄 Syncing upvoted Reddit posts...")
    try:
        user = reddit.user.me()
        print(f"👤 Logged in as: {user.name}")
        
        upvoted_posts = list(user.upvoted(limit=limit))
        print(f"📥 Found {len(upvoted_posts)} upvoted posts")
        
        for i, post in enumerate(upvoted_posts):
            print(f"\n--- Processing {i+1}/{len(upvoted_posts)} ---")
            try:
                send_to_telegram(post)
                # Add small delay between posts to avoid rate limiting
                time.sleep(2)
            except Exception as e:
                print(f"❌ Error processing post {i+1}: {e}")
                continue
                
    except Exception as e:
        print(f"❌ Error in main loop: {e}")

if __name__ == "__main__":
    sync_upvoted()
