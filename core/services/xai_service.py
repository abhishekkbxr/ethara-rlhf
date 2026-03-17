import json
import logging
import os
import time
import traceback

from django.conf import settings

from core.models import SearchLog
from core.services.xai_dspy_client import DSPYXAIClient


logger = logging.getLogger(__name__)


class XAIRateLimitError(Exception):
    """Raised when xAI rate limits a request."""


class XAIQuotaExceededError(Exception):
    """Raised when xAI quota is exhausted."""


class XAIService:
    """Service for interacting with xAI through DSPy."""

    def __init__(self):
        self.MAX_RETRIES = 3
        self.RETRY_DELAY = 1
        self.xai_client = DSPYXAIClient()

    @staticmethod
    def _is_rate_limit_error(error):
        message = str(error).lower()
        return (
            "rate limit" in message
            or "too many requests" in message
            or "status_code=429" in message
            or "429" in message
        )

    @staticmethod
    def _is_quota_error(error):
        message = str(error).lower()
        return "quota" in message or "insufficient_quota" in message or "billing" in message

    def _handle_api_error(self, error):
        if self._is_rate_limit_error(error):
            raise XAIRateLimitError("xAI API rate limit exceeded. Please try again later.")
        if self._is_quota_error(error):
            raise XAIQuotaExceededError("xAI API quota exceeded. Please check your usage and billing.")
        raise Exception(f"Error during xAI API call: {str(error)}")

    def _call_with_retry(self, func, *args, **kwargs):
        """Call xAI with retry logic and exponential backoff."""
        for attempt in range(self.MAX_RETRIES):
            try:
                if attempt > 0:
                    delay = self.RETRY_DELAY * (2 ** (attempt - 1))
                    time.sleep(delay)
                return func(*args, **kwargs)
            except Exception as error:
                if attempt == self.MAX_RETRIES - 1:
                    self._handle_api_error(error)
                logger.warning("xAI call attempt %s failed: %s", attempt + 1, error)
        raise Exception("xAI call failed after retries.")

    def get_channel_video_titles(self, channel_id, limit=8):
        """Get recent video titles for a channel from the database with smart selection logic."""
        from ..models import Video

        try:
            total_videos = Video.objects.filter(channel_id=channel_id).count()

            if total_videos >= 16:
                videos = Video.objects.filter(channel_id=channel_id).order_by("-published_at")[: limit * 2]
                selected_videos = [videos[i] for i in range(0, len(videos), 2)][:limit]
            else:
                selected_videos = Video.objects.filter(channel_id=channel_id).order_by("-published_at")[:limit]

            return [video.title for video in selected_videos]
        except Exception as error:
            logger.error("Error getting video titles for channel %s: %s", channel_id, error)
            return []

    @staticmethod
    def _extract_json_block(content):
        raw = str(content or "").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()

        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end >= start:
            return raw[start : end + 1]
        return raw

    def evaluate_channel_relevance(self, channel_data, recent_videos, batch_id=None, current_index=None, total_channels=None):
        """Evaluate whether a channel is relevant using xAI."""
        try:
            if not channel_data:
                raise ValueError("Channel data is required")

            if batch_id and current_index is not None and total_channels is not None:
                SearchLog.objects.create(
                    batch_id=batch_id,
                    channel_id=channel_data.get("channel_id"),
                    log_message=f"Evaluating relevance for channel {current_index}/{total_channels}: {channel_data.get('channel_name')}",
                )

            channel_description = channel_data.get("channel_description", "") or (
                channel_data.get("meta", {}).get("description", "")
            )

            prompt = "Please evaluate the following YouTube channel:\n\n"
            prompt += f"Channel Name: {channel_data.get('channel_name', 'Unknown')}\n"
            prompt += f"Channel Description: {channel_description}\n"
            prompt += "\nLatest Videos:\n"

            if recent_videos:
                for idx, title in enumerate(recent_videos, 1):
                    prompt += f"{idx}. {title}\n"
            else:
                prompt += "No recent videos available.\n"

            system_prompt = self._get_relevance_system_prompt()
            response_text = self._call_with_retry(
                self.xai_client.complete,
                system_prompt=system_prompt,
                user_prompt=prompt,
                temperature=0.2,
                max_tokens=700,
            )

            result = self._parse_relevance_response(response_text)

            if batch_id and current_index is not None and total_channels is not None:
                SearchLog.objects.create(
                    batch_id=batch_id,
                    channel_id=channel_data.get("channel_id"),
                    log_message=(
                        f"Channel {current_index}/{total_channels} evaluation result: "
                        f"Relevant: {result.get('is_relevant', False)}, "
                        f"Category: {result.get('relevant_category', 'N/A')}, "
                        f"Reason: {result.get('not_relevant_reason', 'N/A')}"
                    ),
                )

            return result

        except Exception as error:
            error_msg = f"Error evaluating channel relevance: {str(error)}"
            logger.error("%s\n%s", error_msg, traceback.format_exc())

            if batch_id:
                SearchLog.objects.create(
                    batch_id=batch_id,
                    channel_id=channel_data.get("channel_id", "unknown"),
                    log_message=f"Error in xAI evaluation: {error_msg}",
                )

            return {
                "is_relevant": False,
                "relevant_category": None,
                "not_relevant_reason": f"Error during evaluation: {str(error)}",
                "channel_language": "en",
            }

    def _parse_relevance_response(self, response_content):
        """Parse xAI response for relevance evaluation."""
        try:
            parsed_json = self._extract_json_block(response_content)
            result = json.loads(parsed_json)

            is_relevant = result.get("eligible", False)
            relevant_category = result.get("usecase_type", "Uncategorized") if is_relevant else None
            not_relevant_reason = None if is_relevant else result.get("reason", "Unknown reason")

            return {
                "is_relevant": is_relevant,
                "relevant_category": relevant_category,
                "not_relevant_reason": not_relevant_reason,
                "channel_language": result.get("language", "en"),
            }

        except json.JSONDecodeError:
            logger.error("Failed to parse xAI response as JSON")
            return {
                "is_relevant": False,
                "relevant_category": None,
                "not_relevant_reason": "Invalid JSON response",
                "channel_language": "en",
            }

    def _get_relevance_system_prompt(self):
        """Get system prompt for relevance evaluation."""
        try:
            prompt_path = os.path.join(settings.BASE_DIR, "prompt", "video_system_prompt.txt")
            if os.path.exists(prompt_path):
                with open(prompt_path, "r") as file:
                    return file.read()
        except Exception as error:
            logger.warning("Could not read system prompt from file: %s", error)

        return """
        You are an expert YouTube channel evaluator. Your task is to determine if a YouTube channel is relevant for potential brand partnerships.
        
        Evaluate the channel based on:
        1. Channel name and description
        2. Recent video content and themes
        3. Potential for brand collaboration
        
        Return your response as valid JSON with this exact format:
        {
            "eligible": true/false,
            "usecase_type": "category name if eligible, null if not",
            "reason": "brief reason if not eligible, null if eligible",
            "language": "detected language code"
        }
        """
