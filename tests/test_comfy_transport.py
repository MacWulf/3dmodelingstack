import io
import unittest
from unittest.mock import patch
from stack3d.adapters.pixelartistry import split


class ComfyTransport(unittest.TestCase):
    def test_submit_ack_timeout_is_independent_of_polling(self):
        def response(*args, **kwargs):
            return io.BytesIO(b'{"prompt_id":"test"}')

        with patch.object(
            split.urllib.request, "urlopen", side_effect=response
        ) as urlopen:
            self.assertEqual(
                split.api(12345, "/prompt", {"prompt": {}}), {"prompt_id": "test"}
            )
            self.assertEqual(urlopen.call_args.kwargs["timeout"], 120)
            split.api(12345, "/history/test")
            self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

    def test_timeout_does_not_duplicate_submission(self):
        with patch.object(
            split.urllib.request, "urlopen", side_effect=TimeoutError("cold validation")
        ) as urlopen:
            with self.assertRaises(TimeoutError):
                split.api(12345, "/prompt", {"prompt": {}})
            self.assertEqual(urlopen.call_count, 1)
