from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound, VideoUnavailable
from typing import List, Dict, Any


from typing import List, Dict, Any
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound, VideoUnavailable

def fetch_video_transcript(video_id: str, language: str = 'en') -> List[Dict[str, Any]]:
    try:
        # Try fetching transcript in the preferred language
        transcript = YouTubeTranscriptApi.get_transcript(video_id)
        return transcript

    except (TranscriptsDisabled, VideoUnavailable):
        # If transcripts are disabled or video is unavailable, return empty
        return []

    except NoTranscriptFound:
        try:
            # Try fetching in any available language
            transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
            # Pick the first transcript available
            transcript = transcript_list.find_transcript([t.language_code for t in transcript_list])
            # Convert FetchedTranscriptSnippet objects to dictionaries
            return transcript.fetch()
        except:
            return []

    except Exception:
        return []


def get_transcript_text(video_id: str, language: str = 'en') -> str:
    transcript_data = fetch_video_transcript(video_id, language)
    
    # Handle both dictionary format and FetchedTranscriptSnippet objects
    if transcript_data:
        # Check if first item is a dictionary or has attributes
        first_item = transcript_data[0]
        if hasattr(first_item, 'text'):
            # FetchedTranscriptSnippet objects - use dot notation
            final_text = ' '.join([entry.text for entry in transcript_data])
        else:
            # Dictionary format - use bracket notation
            final_text = ' '.join([entry['text'] for entry in transcript_data])
    else:
        final_text = ""

    return final_text
