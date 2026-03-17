import os
import json
from apify_client import ApifyClient
from typing import List, Dict, Any, Optional, Union

def extract_tiktok_channels_and_videos(
    search_keywords: Union[str, List[str]],
    apify_token: Optional[str] = None,
    user_limit: int = 2,
    save_to_file: bool = True,
    output_file: str = "tiktok_users_and_videos.json"
) -> List[Dict[str, Any]]:

    token = apify_token or os.environ.get("APIFY_TOKEN")
    if not token:
        raise ValueError("APIFY_TOKEN environment variable not set and no token provided")
    
    client = ApifyClient(token)

    if isinstance(search_keywords, str):
        search_keywords = [search_keywords]
    
    print(f"🔍 Searching TikTok data for: {search_keywords}")
    
    # Use the main TikTok scraper with hashtags search
    search_input = {
        "searchQueries": search_keywords,
        "resultsPerPage": 10,  # Get more results to find diverse users
    }

    try:
        # Step 1: Search for videos with hashtags to find users
        print("🎬 Searching for videos with hashtags...")
        search_run = client.actor("clockworks/tiktok-scraper").call(run_input=search_input)
        video_data = list(client.dataset(search_run["defaultDatasetId"]).iterate_items())
        
        if not video_data:
            print("❗ No videos found")
            return []

        # Step 2: Extract unique usernames from the videos
        usernames = []
        seen_users = set()
        
        for video in video_data:
            author_name = video.get("authorMeta", {}).get("name")
            if author_name and author_name not in seen_users:
                usernames.append(author_name)
                seen_users.add(author_name)
                if len(usernames) >= user_limit:
                    break

        if not usernames:
            print("❗ No users found in video data")
            return []

        print(f"👤 Found users: {usernames}")

        # Step 3: Get profile data for each user
        profile_input = {
            "profiles": usernames,
            "resultsPerPage": 50,  # Get more videos per profile
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
            "oldestPostDateUnified": "5 days",
            "proxyConfig": {"useApifyProxy": True}
        }
        
        print("📊 Getting profile data and videos...")
        profile_run = client.actor("clockworks/tiktok-profile-scraper").call(run_input=profile_input)
        profile_videos = list(client.dataset(profile_run["defaultDatasetId"]).iterate_items())

        # Step 4: Structure the data by user
        user_video_map = {}
        
        for video in profile_videos:
            author_meta = video.get("authorMeta", {})
            author_name = author_meta.get("name", "")
            
            if author_name not in user_video_map:
                user_video_map[author_name] = {
                    "username": author_name,
                    "display_name": author_meta.get("nickName", ""),
                    "user_url": f"https://www.tiktok.com/@{author_name}",
                    "followers": author_meta.get("fans", 0),
                    "following": author_meta.get("following", 0),
                    "hearts": author_meta.get("heart", 0),
                    "videos_count": author_meta.get("video", 0),
                    "bio": author_meta.get("signature", ""),
                    "verified": author_meta.get("verified", False),
                    "videos": []
                }
            
            # Add video data
            user_video_map[author_name]["videos"].append({
                "video_url": video.get("webVideoUrl"),
                "video_id": video.get("id"),
                "description": video.get("text", ""),
                "create_time": video.get("createTimeISO"),
                "duration": video.get("videoMeta", {}).get("duration", 0),
                "views": video.get("playCount", 0),
                "likes": video.get("diggCount", 0),
                "shares": video.get("shareCount", 0),
                "comments": video.get("commentCount", 0),
                "music_name": video.get("musicMeta", {}).get("musicName", ""),
                "music_author": video.get("musicMeta", {}).get("musicAuthor", ""),
                "hashtags": [tag.get("name", "") for tag in video.get("hashtags", [])]
            })

        final_data = list(user_video_map.values())

        if save_to_file:
            with open(output_file, "w", encoding="utf-8") as f:
                json.dump(final_data, f, indent=2, ensure_ascii=False)
            print(f"💾 Structured data saved to {output_file}")

        print(f"✅ Extracted videos for {len(final_data)} users with {sum(len(user['videos']) for user in final_data)} total videos.")
        return final_data

    except Exception as e:
        print(f"❌ Error: {e}")
        raise