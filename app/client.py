import re
import json
import random
import logging
from typing import Dict, Any, Optional
import httpx

logger = logging.getLogger("tiktok_scraper")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3.1 Mobile/15E148 Safari/604.1",
]

def parse_kmb_value(val_str: str) -> int:
    """Parses text metrics like '1.2M', '45.3K', or '100' to an integer."""
    if not val_str:
        return 0
    val_str = val_str.strip().upper()
    try:
        # Extract numerical chunk
        num_match = re.search(r"[\d.]+", val_str)
        if not num_match:
            return 0
        num = float(num_match.group(0))
        if "K" in val_str:
            return int(num * 1_000)
        if "M" in val_str:
            return int(num * 1_000_000)
        if "B" in val_str:
            return int(num * 1_000_000_000)
        return int(num)
    except Exception as e:
        logger.warning(f"Error parsing KMB value '{val_str}': {e}")
        return 0

class TikTokScraperClient:
    def __init__(self):
        self.headers_template = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Sec-Ch-Ua": '"Not A(Brand";v="99", "Google Chrome";v="121", "Chromium";v="121"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }

    async def scrape_profile(self, username: str) -> Dict[str, Any]:
        """
        Scrapes real follower, like, and video metrics of a TikTok creator account.
        Bypasses standard API roadblocks by parsing universal data blocks and meta headers.
        """
        clean_user = username.strip().replace("@", "").lower()
        url = f"https://www.tiktok.com/@{clean_user}"
        
        headers = self.headers_template.copy()
        headers["User-Agent"] = random.choice(USER_AGENTS)

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            logger.info(f"Scraping real profile details from: {url}")
            response = await client.get(url, headers=headers)
            
            if response.status_code == 404:
                raise ValueError(f"TikTok user @{clean_user} does not exist.")
            if response.status_code != 200:
                raise RuntimeError(f"TikTok server returned HTTP {response.status_code} block.")

            html = response.text

            follower_count = 0
            heart_count = 0
            video_count = 0
            following_count = 0
            nickname = clean_user
            signature = ""
            avatar_url = "https://www.tiktok.com/favicon.ico"
            scrap_method = "None"

            # Method A: Parse __UNIVERSAL_DATA_FOR_REHYDRATION__ script tag
            rehydration_match = re.search(
                r'<script\s+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"\s+type="application/json">([\s\S]*?)</script>',
                html
            )
            if rehydration_match:
                try:
                    js_data = json.loads(rehydration_match.group(1))
                    user_detail = js_data.get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail", {})
                    user_info = user_detail.get("userInfo")
                    if user_info:
                        statsObj = user_info.get("stats", {})
                        userObj = user_info.get("user", {})
                        
                        follower_count = statsObj.get("followerCount", 0)
                        heart_count = statsObj.get("heartCount", 0)
                        video_count = statsObj.get("videoCount", 0)
                        following_count = statsObj.get("followingCount", 0)
                        nickname = userObj.get("nickname", nickname)
                        signature = userObj.get("signature", "")
                        avatar_url = userObj.get("avatarLarger") or userObj.get("avatarMedium") or avatar_url
                        scrap_method = "UniversalData"
                except Exception as e:
                    logger.warning(f"Failed parsing universal rehydration data JSON structure: {e}")

            # Method B: Parse SIGI_STATE (Backup fallback)
            if scrap_method == "None":
                sigi_match = re.search(
                    r'<script\s+id="SIGI_STATE"\s+type="application/json">([\s\S]*?)</script>',
                    html
                )
                if sigi_match:
                    try:
                        sigi_json = json.loads(sigi_match.group(1))
                        user_module = sigi_json.get("UserModule", {})
                        users_dict = user_module.get("users", {})
                        stats_dict = user_module.get("stats", {})
                        
                        user_key = next((k for k in users_dict.keys() if k.lower() == clean_user), None)
                        if not user_key and users_dict:
                            user_key = list(users_dict.keys())[0]

                        if user_key:
                          user_profile = users_dict.get(user_key, {})
                          user_stats = stats_dict.get(user_key, {})
                          
                          nickname = user_profile.get("nickname", nickname)
                          signature = user_profile.get("signature", "")
                          avatar_url = user_profile.get("avatarLarger") or user_profile.get("avatarMedium") or avatar_url
                          
                          follower_count = user_stats.get("followerCount", 0)
                          heart_count = user_stats.get("heartCount", 0)
                          video_count = user_stats.get("videoCount", 0)
                          following_count = user_stats.get("followingCount", 0)
                          scrap_method = "SigiState"
                    except Exception as e:
                        logger.warning(f"Failed parsing SIGI_STATE JSON structure: {e}")

            # Method C: Parse SEO meta description (Robust final HTML parser)
            if scrap_method == "None" or follower_count == 0:
                meta_match = re.search(r'<meta\s+property="og:description"\s+content="([^"]+)"', html, re.IGNORECASE) or \
                             re.search(r'<meta\s+name="description"\s+content="([^"]+)"', html, re.IGNORECASE)
                if meta_match:
                    description = meta_match.group(1)
                    logger.info(f"Extracting SEO metadata: {description}")
                    
                    follow_match = re.search(r"([\d.]+[KMB]?)\s*Follower", description, re.IGNORECASE)
                    following_match = re.search(r"([\d.]+[KMB]?)\s*Following", description, re.IGNORECASE)
                    likes_match = re.search(r"([\d.]+[KMB]?)\s*Like", description, re.IGNORECASE)
                    
                    if follow_match:
                        follower_count = parse_kmb_value(follow_match.group(1))
                    if following_match:
                        following_count = parse_kmb_value(following_match.group(1))
                    if likes_match:
                        heart_count = parse_kmb_value(likes_match.group(1))
                        
                    if follower_count > 0:
                        scrap_method = "SEO_Meta"
                        
            if avatar_url == "https://www.tiktok.com/favicon.ico":
                og_image = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', html, re.IGNORECASE)
                if og_image:
                    avatar_url = og_image.group(1)
            
            if nickname == clean_user:
                og_title = re.search(r'<meta\s+property="og:title"\s+content="([^"]+)"', html, re.IGNORECASE)
                if og_title:
                    nickname = og_title.group(1).split("(@")[0].strip()

            if scrap_method == "None":
                logger.error(f"Scraping blocked or captcha triggered. HTML Length: {len(html)}")
                raise RuntimeError("Access blocked by TikTok anti-bot mechanisms. Try again later.")

            return {
                "username": clean_user,
                "nickname": nickname,
                "signature": signature,
                "avatar_url": avatar_url,
                "follower_count": follower_count,
                "following_count": following_count,
                "heart_count": heart_count,
                "video_count": video_count,
                "scrap_method": scrap_method
            }
