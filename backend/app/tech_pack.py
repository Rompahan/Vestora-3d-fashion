"""Create a sample-development pack from one immutable fitting result."""

import base64
import binascii
import csv
import io
import json
import zipfile
from typing import Literal, Optional

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from backend.app.technical_views import technical_views
from backend.blender.garment_profiles import GARMENT_PROFILES

GARMENT_NAMES = {"shirt": "T-shirt", "hoodie": "Hoodie", "jacket": "Jacket"}
BODY_LABELS = {
    "height": "Height", "chest": "Chest circumference", "waist": "Waist circumference",
    "hips": "Hip circumference", "shoulders": "Shoulder width", "neck": "Neck circumference",
    "arm_length": "Arm length", "inseam": "Inseam",
}
GUIDE_LABELS = {
    "torso_height": "Shoulder guide to hem (vertical)", "chest_width": "Chest guide width",
    "waist_width": "Waist guide width", "hem_width": "Hem guide width",
    "sleeve_l_length": "Left sleeve centerline", "sleeve_r_length": "Right sleeve centerline",
}
ENVELOPE_LABELS = {"width": "Overall width across sleeves", "height": "Overall height", "depth": "Overall depth"}
COMPONENTS = {
    "shirt": [
        {"component": "Body and short sleeves", "reference": "Main shell; confirm fabric composition and GSM"},
        {"component": "Crew neck finish", "reference": "Visible neckline; confirm binding and construction"},
        {"component": "Hem, sleeve finish and stitching", "reference": "Confirm thread, stitch type and seam allowances"},
    ],
    "hoodie": [
        {"component": "Body and long sleeves", "reference": "Main shell; confirm fabric composition and GSM"},
        {"component": "Hood and front pouch pocket", "reference": "Visible model features; confirm lining and construction"},
        {"component": "Cuffs and bottom hem", "reference": "Confirm rib/finish, thread and stitch type"},
    ],
    "jacket": [
        {"component": "Outer shell and long sleeves", "reference": "Main shell; confirm fabric composition and GSM"},
        {"component": "Collar, front opening and cuffs", "reference": "Confirm closure, hardware, lining and finishes"},
        {"component": "Inner shirt in 3D asset", "reference": "Layered visual reference; confirm sample scope with atelier"},
    ],
}
PENDING = [
    "Confirm fabric composition, GSM, stretch and shrinkage using a physical swatch.",
    "Confirm all trims, labels, hardware and thread against the selected style.",
    "Create and approve flat patterns, seam allowances and construction stitches.",
    "Define finished-garment points of measure, grading and tolerances on a sample.",
    "Confirm care instructions and approve a physical fit sample before production.",
]


class TechPackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fit_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    format: Literal["pdf", "zip"] = "pdf"
    # Optional original viewer reference, never a filesystem path.
    fabric_reference: Optional[str] = Field(default=None, max_length=14_000_100)


def uploaded_reference(encoded):
    if encoded is None:
        return None
    try:
        prefix, payload = encoded.split(",", 1)
        if prefix not in ("data:image/png;base64", "data:image/jpeg;base64"):
            raise ValueError("Invalid reference image type")
        raw = base64.b64decode(payload, validate=True)
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError("Reference exceeds 10 MB")
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("PNG", "JPEG") or image.width * image.height > 25_000_000:
                raise ValueError("Invalid reference image dimensions")
            image.thumbnail((1200, 1200))
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, format="PNG")
            return buffer.getvalue()
    except (ValueError, binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError("Fabric reference must be a valid PNG or JPEG, up to 10 MB and 25 megapixels") from error


def fitted_fabric(document, binary, design):
    if design["pattern"] == "original":
        return None
    name = {"denim": "denim", "camouflage": "camo"}[design["pattern"]]
    # The image embedded by Blender already includes any requested color tint.
    for image in document.get("images", []):
        if name in image.get("name", "").lower():
            view = document["bufferViews"][image["bufferView"]]
            start = view.get("byteOffset", 0)
            with Image.open(io.BytesIO(binary[start:start + view["byteLength"]])) as texture:
                texture.thumbnail((1200, 1200))
                result = io.BytesIO()
                texture.convert("RGB").save(result, format="PNG")
                return result.getvalue()
    raise ValueError("Fitted fabric missing from garment GLB")


def measurement_rows(record, bounds):
    rows = []
    body = record["body_measurements"]
    if body:
        for key, label in BODY_LABELS.items():
            rows.append({"category": "avatar", "point": key, "label": label, "requested_cm": body["requested_cm"][key],
                         "value_cm": body["actual_cm"][key], "method": "Body Engine measured avatar"})
    for key, label in GUIDE_LABELS.items():
        rows.append({"category": "fitting_guide", "point": key, "label": label, "requested_cm": None,
                     "value_cm": record["fit_metrics"]["fitting_guides_cm"][key], "method": "3D fitting target before collision and drape"})
    for key, label in ENVELOPE_LABELS.items():
        rows.append({"category": "mesh_envelope", "point": key, "label": label, "requested_cm": None,
                     "value_cm": bounds[key], "method": "Final GLB axis-aligned span"})
    return rows


def build_spec(record, bounds, reference_kind):
    return {
        "schema_version": 1,
        "style_code": f"VST-{record['garment_id'].upper()}-{record['fit_id'][:8].upper()}",
        "style_name": GARMENT_NAMES[record["garment_id"]],
        "source_asset": GARMENT_PROFILES[record["garment_id"]]["file"],
        "units": "cm",
        "status": "Sample development draft",
        "created_at": record["created_at"],
        "fit_id": record["fit_id"],
        "body_id": record["body_id"],
        "body_measurements": record["body_measurements"],
        "requested_design": record["fit_metrics"]["design"],
        "applied_design": record["fit_metrics"]["applied_design"],
        "fit_metrics": record["fit_metrics"],
        "geometry_bounds_cm": bounds,
        "measurements": measurement_rows(record, bounds),
        "fabric_reference": reference_kind,
        "components": COMPONENTS[record["garment_id"]] + [
            {"component": "Labels and packaging", "reference": "Awaiting atelier specification"},
            {"component": "Care instructions", "reference": "Awaiting material testing"},
        ],
        "production_confirmation": PENDING,
    }


INK = HexColor("#20202b")
MUTED = HexColor("#676777")
PURPLE = HexColor("#59378e")
LINE = HexColor("#e5e3eb")
PAGE_W, PAGE_H = A4
MARGIN = 40
RIGHT = PAGE_W - MARGIN


def label(pdf, text, x, y, size=10, bold=False, color=INK):
    pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    pdf.setFillColor(color)
    pdf.drawString(x, y, text)


def right_label(pdf, text, x, y, size=10):
    pdf.setFont("Helvetica", size)
    pdf.setFillColor(MUTED)
    pdf.drawRightString(x, y, text)


def page_header(pdf, spec, title, page):
    label(pdf, "VESTORA", MARGIN, PAGE_H - 40, 15, True, PURPLE)
    right_label(pdf, spec["style_code"], RIGHT, PAGE_H - 39)
    pdf.setStrokeColor(LINE)
    pdf.line(MARGIN, PAGE_H - 52, RIGHT, PAGE_H - 52)
    label(pdf, title, MARGIN, PAGE_H - 85, 25, True)
    label(pdf, "SAMPLE DEVELOPMENT DRAFT", MARGIN, PAGE_H - 105, 9, True, PURPLE)
    pdf.line(MARGIN, 38, RIGHT, 38)
    label(pdf, "Vestora | Technical specification", MARGIN, 22, 9, color=MUTED)
    right_label(pdf, f"{page} / 3", RIGHT, 22, 9)


def section(pdf, text, y):
    label(pdf, text, MARGIN, y, 13, True)
    pdf.setStrokeColor(LINE)
    pdf.line(MARGIN, y - 8, RIGHT, y - 8)
    return y - 26


def row(pdf, title, value, y, secondary=None):
    label(pdf, title, MARGIN + 6, y, 10, color=MUTED)
    label(pdf, value, 280, y, 10, True)
    if secondary is not None:
        right_label(pdf, secondary, RIGHT - 6, y)
    pdf.setStrokeColor(LINE)
    pdf.line(MARGIN, y - 7, RIGHT, y - 7)
    return y - 22


def cm(value):
    return f"{float(value):.2f}"


def signed_cm(value):
    return f"{float(value):+.2f} cm"


def design_text(design, field):
    value = design[field]
    if field in ("length_delta_cm", "sleeve_delta_cm"):
        return signed_cm(value)
    return value or "Original"


def render_pdf(spec, front, back, reference):
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    pdf.setTitle(f"Vestora Tech Pack - {spec['style_code']}")
    pdf.setAuthor("Vestora")
    pdf.setCreator("Vestora Tech Pack")

    page_header(pdf, spec, spec["style_name"] + " / Tech Pack", 1)
    label(pdf, f"Fitting completed {spec['created_at'][:10]} UTC", MARGIN, 710, 10, color=MUTED)
    view_width = (RIGHT - MARGIN - 12) / 2
    view_height = view_width * 0.75
    for x, title, picture in ((MARGIN, "FRONT", front), (MARGIN + view_width + 12, "BACK", back)):
        label(pdf, title, x, 683, 9, True, MUTED)
        pdf.drawImage(ImageReader(io.BytesIO(picture)), x, 675 - view_height, width=view_width, height=view_height)
    label(pdf, "Orthographic views of the fitted mesh; material reference shown below.", MARGIN, 469, 9, color=MUTED)

    y = section(pdf, "Design specification", 437)
    label(pdf, "Parameter", MARGIN + 6, y, 9, True, MUTED)
    label(pdf, "Requested", 280, y, 9, True, MUTED)
    right_label(pdf, "Applied", RIGHT - 6, y, 9)
    y -= 22
    for field, title in (("fit", "Fit"), ("length_delta_cm", "Hem change"), ("sleeve_delta_cm", "Sleeve change"),
                         ("color", "Color"), ("pattern", "Fabric pattern")):
        y = row(pdf, title, design_text(spec["requested_design"], field), y, design_text(spec["applied_design"], field))
    y = section(pdf, "Material reference", y - 10)
    if reference:
        pdf.drawImage(ImageReader(io.BytesIO(reference)), MARGIN + 6, y - 76, 90, 90, preserveAspectRatio=True, anchor="c")
    elif spec["applied_design"]["color"]:
        pdf.setFillColor(HexColor(spec["applied_design"]["color"]))
        pdf.roundRect(MARGIN + 6, y - 48, 72, 56, 5, fill=1, stroke=0)
    description = {"uploaded_preview": "Uploaded viewer fabric reference",
                   "fitted_texture": "Embedded fitted fabric texture",
                   "solid_color": "Applied HEX color", "original": "Original garment asset material"}[spec["fabric_reference"]]
    label(pdf, description, 150, y, 11, True)
    if spec["fabric_reference"] == "uploaded_preview":
        label(pdf, "Reference image only; the GLB retains its fitted material.", 150, y - 18, 9, color=MUTED)
    label(pdf, "Composition, weight and supplier require physical confirmation.", 150, y - 36, 9, color=MUTED)
    pdf.showPage()

    page_header(pdf, spec, "Measurement specification", 2)
    y = section(pdf, "Avatar measurements (cm)", 710)
    if spec["body_measurements"]:
        label(pdf, "Point of measure", MARGIN + 6, y, 9, True, MUTED)
        label(pdf, "Requested", 280, y, 9, True, MUTED)
        right_label(pdf, "Measured", RIGHT - 6, y, 9)
        y -= 22
        for item in spec["measurements"]:
            if item["category"] == "avatar":
                y = row(pdf, item["label"], cm(item["requested_cm"]), y, cm(item["value_cm"]))
    else:
        label(pdf, "Body measurement record unavailable. Regenerate the avatar for a complete pack.", MARGIN + 6, y, 10, color=MUTED)
        y -= 32
    y = section(pdf, "Garment fitting guides (cm)", y - 8)
    label(pdf, "Computed 3D target spans before collision correction and drape.", MARGIN + 6, y, 9, color=MUTED)
    y -= 22
    for item in spec["measurements"]:
        if item["category"] == "fitting_guide":
            y = row(pdf, item["label"], cm(item["value_cm"]), y)
    y = section(pdf, "Final garment mesh envelope (cm)", y - 8)
    for item in spec["measurements"]:
        if item["category"] == "mesh_envelope":
            y = row(pdf, item["label"], cm(item["value_cm"]), y)
    label(pdf, "Guide spans and mesh bounds are upright 3D measurements.", MARGIN + 6, y - 5, 9, color=MUTED)
    label(pdf, "Confirm flat finished-garment measurements and tolerances on a physical sample.", MARGIN + 6, y - 20, 9, color=MUTED)
    pdf.showPage()

    page_header(pdf, spec, "Sample and production notes", 3)
    y = section(pdf, "Material and component list", 710)
    for component in spec["components"]:
        label(pdf, component["component"], MARGIN + 6, y, 10, True)
        label(pdf, component["reference"], MARGIN + 6, y - 15, 10, color=MUTED)
        pdf.setStrokeColor(LINE)
        pdf.line(MARGIN, y - 22, RIGHT, y - 22)
        y -= 41
    y = section(pdf, "Digital fitting quality", y - 4)
    metrics = spec["fit_metrics"]
    simulation = metrics["cloth_simulation"]
    status = "Applied" if simulation["applied"] else "Unavailable - geometric fit retained" if simulation["requested"] else "Disabled"
    y = row(pdf, "Residual inside vertices", str(metrics["remaining_penetrations"]), y)
    counts = f'{metrics["surface_intersections"]} / {metrics.get("self_intersections", "Not measured")}'
    y = row(pdf, "Body / fabric intersection pairs", counts, y)
    y = row(pdf, "Physical drape preview", status, y)
    if simulation["applied"]:
        y = row(pdf, "Maximum simulated displacement", cm(simulation["max_displacement_cm"]) + " cm", y)
    if metrics["remaining_penetrations"] or metrics["surface_intersections"] or metrics.get("self_intersections"):
        label(pdf, "Residual mesh contacts require review before sampling.", MARGIN + 6, y - 2, 10, True, PURPLE)
        y -= 22
    y = section(pdf, "Atelier approval checklist", y - 10)
    for item in PENDING:
        pdf.setStrokeColor(MUTED)
        pdf.rect(MARGIN + 6, y - 1, 9, 9, fill=0, stroke=1)
        label(pdf, item, MARGIN + 23, y, 9.5)
        y -= 25
    label(pdf, "Pattern maker / atelier", MARGIN + 6, y - 14, 10, True, MUTED)
    pdf.setStrokeColor(LINE)
    pdf.line(MARGIN + 125, y - 16, RIGHT, y - 16)
    label(pdf, "Sample approval date", MARGIN + 6, y - 45, 10, True, MUTED)
    pdf.line(MARGIN + 125, y - 47, RIGHT, y - 47)
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def measurement_csv(spec):
    result = io.StringIO(newline="")
    writer = csv.DictWriter(result, fieldnames=("category", "point", "label", "requested_cm", "value_cm", "method"))
    writer.writeheader()
    writer.writerows(spec["measurements"])
    return result.getvalue().encode("utf-8-sig")


def export_tech_pack(record, garment_path, output_format, uploaded=None):
    front, back, bounds, document, binary = technical_views(garment_path)
    design = record["fit_metrics"]["applied_design"]
    reference = uploaded if uploaded is not None else fitted_fabric(document, binary, design)
    reference_kind = "uploaded_preview" if uploaded is not None else "fitted_texture" if reference else "solid_color" if design["color"] else "original"
    spec = build_spec(record, bounds, reference_kind)
    pdf = render_pdf(spec, front, back, reference)
    filename = f"{spec['style_code']}-tech-pack"
    if output_format == "pdf":
        return pdf, filename + ".pdf", "application/pdf"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("tech-pack.pdf", pdf)
        package.writestr("measurements.csv", measurement_csv(spec))
        package.writestr("specification.json", json.dumps(spec, indent=2, allow_nan=False))
        package.writestr("front.png", front)
        package.writestr("back.png", back)
        if reference:
            package.writestr("fabric-reference.png", reference)
        package.write(garment_path, "garment.glb", compress_type=zipfile.ZIP_STORED)
    return output.getvalue(), filename + ".zip", "application/zip"
