"""Design interpretation and validation without a network or API key."""

import io
import json
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from backend.app.ai_design import (
    DesignProviderError, DesignRequest, GarmentDesign, interpret_design,
)
from backend.design_contract import DEFAULT_DESIGN


class DesignTests(unittest.TestCase):
    def interpret(self, prompt, design=None):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            return interpret_design(DesignRequest(
                garment_id="shirt", prompt=prompt, current_design=design or GarmentDesign(),
            ))

    def test_english_and_russian(self):
        for prompt in (
            "Make it oversized and blue and shorten sleeves by 3 cm",
            "Сделай оверсайз, укороти рукава на 3 см и сделай синим",
        ):
            result = self.interpret(prompt)
            self.assertEqual(result["provider"], "local")
            self.assertEqual(result["design"], {**DEFAULT_DESIGN, "fit": "oversized", "color": "#2563C9", "sleeve_delta_cm": -3})
            self.assertTrue(result["changed"])

    def test_relative_edits_and_limits(self):
        result = self.interpret("shorten by 20 cm and denim", GarmentDesign(length_delta_cm=-3, color="#112233"))
        self.assertEqual(result["design"]["length_delta_cm"], -12)
        self.assertEqual(result["design"]["pattern"], "denim")
        self.assertEqual(result["design"]["color"], "#112233")
        self.assertTrue(result["unsupported"])

    def test_unsupported_and_reset(self):
        original = GarmentDesign(fit="slim", color="#123456")
        result = self.interpret("add a pocket", original)
        self.assertFalse(result["changed"])
        self.assertTrue(result["unsupported"])
        result = self.interpret("reset color", original)
        self.assertEqual(result["design"]["fit"], "slim")
        self.assertIsNone(result["design"]["color"])
        self.assertEqual(self.interpret("reset design", original)["design"], DEFAULT_DESIGN)

    def test_invalid_design(self):
        for design in ({"fit": "huge"}, {"color": "red"}, {"sleeve_delta_cm": 999}, {"color": "#123456", "path": "/tmp"}):
            with self.assertRaises(ValidationError):
                GarmentDesign.model_validate(design)

    @patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"})
    @patch("backend.app.ai_design.urllib.request.urlopen")
    def test_gemini_contract(self, urlopen):
        design = {**DEFAULT_DESIGN, "fit": "slim", "pattern": "camouflage"}
        output = {"design": design, "unsupported": []}
        response = {"status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(output)}]}]}
        urlopen.return_value = io.BytesIO(json.dumps(response).encode())
        req = DesignRequest(garment_id="hoodie", prompt="Tailored camouflage look")
        result = interpret_design(req)
        self.assertEqual(result["design"], design)
        self.assertEqual(result["provider"], "gemini")
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertFalse(payload["store"])
        self.assertEqual(payload["response_format"]["mime_type"], "application/json")
        output["design"]["fit"] = "unavailable"
        response["steps"][0]["content"][0]["text"] = json.dumps(output)
        urlopen.return_value = io.BytesIO(json.dumps(response).encode())
        with self.assertRaises(DesignProviderError):
            interpret_design(req)


if __name__ == "__main__":
    unittest.main()
