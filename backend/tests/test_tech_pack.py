"""End-to-end Tech Pack regression using the real Body Engine and Blender fit."""

import base64
import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image

from backend.app import fit_records, main
from backend.tests.test_garment_fitting import glb_document
from backend.app.ai_design import GarmentDesign
from backend.app.tech_pack import TechPackRequest, uploaded_reference


class TechPackTests(unittest.TestCase):
    def test_reference_validation(self):
        buffer = io.BytesIO()
        Image.new("RGB", (32, 32), "#235678").save(buffer, "PNG")
        data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
        self.assertEqual(Image.open(io.BytesIO(uploaded_reference(data))).size, (32, 32))
        for value in ("file:///tmp/fabric.png", "data:image/png;base64,invalid", "data:image/svg+xml;base64,AAAA"):
            with self.assertRaises(ValueError):
                uploaded_reference(value)

    def test_real_export_for_all_garments(self):
        with tempfile.TemporaryDirectory() as directory:
            generated = Path(directory) / "generated"
            records = Path(directory) / "records"
            generated.mkdir()
            with patch.object(main, "GENERATED_DIR", generated), patch.object(fit_records, "RECORDS_DIR", records):
                body = main.generate_body(main.BodyMeasurements(
                    height=175, chest=90, waist=78, hips=92, shoulders=46, neck=39, arm_length=62, inseam=84,
                ))
                designs = {
                    "shirt": GarmentDesign(fit="oversized", length_delta_cm=-6, sleeve_delta_cm=-3, color="#2563C9"),
                    "hoodie": GarmentDesign(fit="slim", length_delta_cm=4, sleeve_delta_cm=-8, pattern="denim"),
                    "jacket": GarmentDesign(fit="oversized", length_delta_cm=-4, sleeve_delta_cm=-5, color="#327454", pattern="camouflage"),
                }
                for garment_id, design in designs.items():
                    with self.subTest(garment=garment_id):
                        fit = main.fit_garment(main.GarmentFitRequest(
                            body_id=body["body_id"], garment_id=garment_id, design=design, simulate_cloth=garment_id == "jacket",
                        ))
                        self.assertTrue(fit["tech_pack_body_available"])
                        self.assertEqual(fit["fit_metrics"]["remaining_penetrations"], 0)
                        self.assertEqual(fit["fit_metrics"]["surface_intersections"], 0)
                        self.assertEqual(fit["fit_metrics"]["self_intersections"], 0)
                        if design.pattern in ("denim", "camouflage"):
                            doc = glb_document(generated / f"garment_{fit['fit_id']}.glb")
                            scales = [
                                texture.get("extensions", {}).get("KHR_texture_transform", {}).get("scale")
                                for material in doc["materials"]
                                if (texture := material.get("pbrMetallicRoughness", {}).get("baseColorTexture"))
                            ]
                            if design.pattern == "denim":
                                self.assertIn([12, 12], scales)
                            else:
                                self.assertNotIn([12, 12], scales)
                        if garment_id == "jacket":
                            self.assertTrue(fit["fit_metrics"]["cloth_simulation"]["applied"])
                        pdf = main.export_fitted_tech_pack(TechPackRequest(fit_id=fit["fit_id"], format="pdf"))
                        self.assertEqual(pdf.media_type, "application/pdf")
                        self.assertTrue(pdf.body.startswith(b"%PDF"))
                        archive = main.export_fitted_tech_pack(TechPackRequest(fit_id=fit["fit_id"], format="zip"))
                        self.assertEqual(archive.media_type, "application/zip")
                        with zipfile.ZipFile(io.BytesIO(archive.body)) as package:
                            self.assertIsNone(package.testzip())
                            self.assertEqual(package.read("garment.glb"), (generated / f"garment_{fit['fit_id']}.glb").read_bytes())
                            self.assertEqual(package.read("tech-pack.pdf")[:4], b"%PDF")
                            specification = json.loads(package.read("specification.json"))
                            self.assertEqual(specification["fit_id"], fit["fit_id"])
                            self.assertEqual(specification["requested_design"], design.model_dump())
                            self.assertEqual(specification["body_measurements"]["actual_cm"], body["actual_measurements"])
                            self.assertEqual(specification["fit_metrics"], fit["fit_metrics"])
                            self.assertEqual(len(specification["components"]), 5)
                            rows = list(csv.DictReader(io.StringIO(package.read("measurements.csv").decode("utf-8-sig"))))
                            self.assertEqual(len(rows), 17)
                            self.assertTrue(all(float(row["value_cm"]) > 0 for row in rows))
                            self.assertNotEqual(package.read("front.png"), package.read("back.png"))
                            if design.pattern != "original":
                                with Image.open(io.BytesIO(package.read("fabric-reference.png"))) as reference:
                                    self.assertTrue(any(high - low > 20 for low, high in reference.getextrema()))
                image = io.BytesIO()
                Image.new("RGB", (12, 12), "#663399").save(image, "PNG")
                uploaded = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
                archive = main.export_fitted_tech_pack(TechPackRequest(fit_id=fit["fit_id"], format="zip", fabric_reference=uploaded))
                with zipfile.ZipFile(io.BytesIO(archive.body)) as package:
                    self.assertEqual(json.loads(package.read("specification.json"))["fabric_reference"], "uploaded_preview")
                    self.assertEqual(Image.open(io.BytesIO(package.read("fabric-reference.png"))).getpixel((0, 0)), (102, 51, 153))
                # Legacy avatar GLBs still fit. A pack can be exported with explicit missing body measurements.
                fit_records.record_path("body", body["body_id"]).unlink()
                legacy = main.fit_garment(main.GarmentFitRequest(body_id=body["body_id"], garment_id="jacket"))
                self.assertFalse(legacy["tech_pack_body_available"])
                archive = main.export_fitted_tech_pack(TechPackRequest(fit_id=legacy["fit_id"], format="zip"))
                with zipfile.ZipFile(io.BytesIO(archive.body)) as package:
                    self.assertIsNone(json.loads(package.read("specification.json"))["body_measurements"])
                    rows = list(csv.DictReader(io.StringIO(package.read("measurements.csv").decode("utf-8-sig"))))
                    self.assertEqual(len(rows), 9)
                # A legacy fit may be downloaded as GLB; a new fitting is needed for the stored specification.
                fit_records.record_path("fit", fit["fit_id"]).unlink()
                with self.assertRaises(HTTPException) as error:
                    main.export_fitted_tech_pack(TechPackRequest(fit_id=fit["fit_id"]))
                self.assertEqual(error.exception.status_code, 409)
                with self.assertRaises(HTTPException) as error:
                    main.export_fitted_tech_pack(TechPackRequest(fit_id="0" * 32))
                self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
