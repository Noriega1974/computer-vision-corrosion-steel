# PixelRust

**Computer vision system to quantify surface corrosion on galvanized steel.**

A user photographs a galvanized steel plate. The system finds the plate, marks the corroded (red rust) pixels, reports what percentage of the plate is corroded and assigns a corrosion level. A web dashboard keeps the history of every plate so its evolution can be followed over time.

Undergraduate final project (Proyecto Final), Electronic Engineering program, Department of Electrical and Electronic Engineering, Universidad del Norte, Barranquilla, Colombia, November 2026.

Original thesis title (Spanish): *Sistema de visión artificial para cuantificar corrosión superficial en acero galvanizado*.

[Watch the video](https://youtu.be/s2XlFHYBuXA) | [Read the final report (Spanish, PDF)](docs/PixelRust_final_report_ES.pdf) | [Institutional repository record](https://hdl.handle.net/10584/14577) | [Live web app](https://computer-vision-corrosion-steel.vercel.app) | [Try the read-only demo](#live-demo) | [Results](#results) | [Architecture](#architecture)

**Try it:** open the [live web app](https://computer-vision-corrosion-steel.vercel.app) and press **Ver demo**, or sign in with `demo@example.com` / `PixelRustDemo2026` (read-only).

## Overview

Corrosion inspection of metal surfaces is usually visual and subjective: two inspectors can disagree on how much of a surface is affected, and comparing a plate with itself a month later is hard. PixelRust supports that inspection with an image-based estimate. A semantic segmentation model (a neural network that labels every pixel of an image) classifies each pixel as rust or not rust, and the rust area is divided by the area of the plate.

On plates excluded from training, the production model reaches an IoU of 0.809 (overlap between predicted and hand-labeled rust), an average area error of 1.24 percentage points over the plate, and the correct corrosion level in 94.2 % of the photos.

| Input photo | Plate located | Corrosion segmented |
|:---:|:---:|:---:|
| ![Original photo of a corroded galvanized plate](frontend/public/guia/paso1-original.jpg) | ![The plate outlined in green](frontend/public/guia/paso2-placa.jpg) | ![Corroded pixels painted red inside the plate outline](frontend/public/guia/paso3-corrosion.jpg) |
| 1. The photo as taken. | 2. The plate is outlined, so the background is not counted. | 3. Rust pixels (red) give the % of plate area corroded. |

## How it works

1. **Upload.** The web app sends the photo straight to private cloud storage, so large phone photos are not limited by the API payload size. EXIF orientation is applied so the photo is always upright.
2. **Plate separation.** A small secondary U-Net (MobileNetV2 encoder, 512 x 512 input) segments the metal plate and keeps its largest connected region. Counting only the plate matters because floor, wall or sky would otherwise dilute the percentage. If this step fails or the plate covers less than 3 % of the photo, the system falls back to the whole photo and records which base was used.
3. **Corrosion segmentation.** The main U-Net (ResNet34 encoder, exported to ONNX) runs on the photo resized to a 1024 x 1024 canvas. A pixel is rust when its probability is above 0.5.
4. **Measurement.** Corroded area over plate area gives the percentage. Pixel-level outlines of each rust region are simplified and stored so the web app can draw them over the photo.
5. **Corrosion level.** The percentage maps to four levels, derived from the Rp rating of ISO 10289:

   | Corroded area | Level |
   |---|---|
   | below 0.05 % | No corrosion |
   | 0.05 % to below 10 % | Mild |
   | 10 % to below 25 % | Moderate |
   | 25 % or more | Severe |

6. **Record.** The photo, the result and the weather at the capture date are stored. The measurement is attached to a monitoring point inside a company zone, which builds the history shown in the dashboard.

## Models and training

**Dataset.** Photos of galvanized steel plates corroded in a salt-fog chamber (accelerated corrosion test). The tests were run by the university's Mechanical Engineering department; the authors defined the photo capture protocol (daily photos, several positions, natural light without flash) and used the data delivered. The final set has 8,692 photos of 40 plates. Masks were drawn on [Roboflow](https://roboflow.com), helped by SAM, and later by the team's own auto-labeler (the U-Net trained so far plus SAM): it proposed masks for each new batch, the team reviewed and corrected every image, and the model was retrained on the enlarged set.

**Split by plate.** Photos of the same plate look alike across days, so a random split by photo would leak information and inflate the results. The data were split by plate instead: 28 plates for training (6,210 photos), 6 for validation (1,237) and 6 for testing (1,245). Thresholds and checkpoints were chosen on the validation plates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/dataset_split_dark.png">
  <img alt="Dataset split by plate: training 28 plates and 6,210 photos; validation 6 and 1,237; test 6 and 1,245" src="docs/figures/dataset_split_light.png">
</picture>

**Why U-Net.** The task is to measure area, not to count objects, so semantic segmentation fits. A U-Net with a ResNet34 encoder was compared with YOLOv8n-seg (instance segmentation, confidence threshold 0.25) on identical data and the same evaluation code. In a separate comparative study, U-Net++ (IoU 0.606) and U-Net with scSE attention (0.607) tied with the plain U-Net (0.605), so the simpler architecture was kept.

**Threshold.** For the U-Net, validation IoU barely changes between thresholds 0.3 and 0.7, so 0.5 (the natural midpoint of the sigmoid) was kept.

## Results

Test set: 1,245 photos from 6 plates not used for training. "pp" means percentage points.

| Metric | U-Net (ResNet34) | YOLOv8n-seg |
|---|:---:|:---:|
| IoU | **0.809** | 0.620 |
| Dice | **0.894** | 0.766 |
| Mean area error over the plate | **1.24 pp** | 3.43 pp |
| Correct corrosion level over the plate | **94.2 %** | 77.9 % |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/results_unet_vs_yolo_dark.png">
  <img alt="Bar charts comparing U-Net and YOLOv8n-seg: pixel agreement, area error and correct level" src="docs/figures/results_unet_vs_yolo_light.png">
</picture>

<details>
<summary>Additional metrics and error distribution</summary>

Additional U-Net figures: pixel precision 0.896 and recall 0.893; per-photo sensitivity 99.9 % (photos with corrosion in which corrosion was detected) and specificity 97.1 % (clean photos correctly left clean); 95 % confidence interval of the mean plate-area error, 0.95 to 1.49 pp (resampling the six test plates).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/area_error_distribution_dark.png">
  <img alt="Cumulative distribution of absolute plate-area error for both models, axis cut at 30 percentage points (2 U-Net and 5 YOLO photos lie beyond it)" src="docs/figures/area_error_distribution_light.png">
</picture>

Each curve shows the share of test photos whose absolute error is at or below a given value. This complements the mean: most photos have small errors, but a few have large errors.

</details>

**Expert validation.** A corrosion expert reviewed 30 photos (8 without corrosion, 11 mild, 8 moderate, 3 severe). Corrosion was detected in the 22 of 22 photos that had it, with no false alarms in the 8 clean ones, and the expert judged the measured area reasonable in 24 of 30 photos. The six photos not confirmed were mostly covered by salt deposits that hid the surface.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/expert_review_dark.png">
  <img alt="Stacked bars of the 30 photos reviewed by the expert, by reference level" src="docs/figures/expert_review_light.png">
</picture>

**Tracking over time.** In an offline evaluation across the days of the test run (not the app's live chart), the system's area per plate follows the reference with a Spearman correlation between 0.97 and 1.00. Example: plate C3-B2 on day 17, 71.2 % in the reference and 70.9 % in the system.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/tracking_over_time_dark.png">
  <img alt="Corroded area per day for four test plates, reference versus system" src="docs/figures/tracking_over_time_light.png">
</picture>

**Speed and cost.** About 3.5 s of server-side analysis per photo (maximum 6.21 s; upload time not included), at roughly USD 0.0002 per photo in observed cloud cost during November 1–15, 2026 (not a current price quote). YOLOv8n-seg is 2.1 times faster (1.65 s) but works on the whole photo, without the plate separator. In a check with 100 real uploads in production, the U-Net's mean area error was 1.08 pp and the level was correct in 93 of 100.

**Capture conditions.** A dedicated test with 204 photos covered 17 capture situations on 4 plates (direct sun, low light, flash, tilt, distance, wet or dirty plate, among others). Flash and low light over-estimate the area, and soil or low light can hide corrosion on heavily corroded plates. Best results come from good light, a distance of 30 cm or less, a plain background and a clean, dry plate.

**How to read these numbers.** The metrics measure agreement with the reference masks, not an independent laboratory measurement. Part of the test masks started from auto-labeler proposals (IoU 0.878 on those versus 0.724 on masks drawn fully by hand), so the agreement on hand-drawn masks is the more conservative figure. Errors in the corrosion level happen only between neighboring levels.

## Architecture

```mermaid
flowchart LR
    U[User browser] -->|HTTPS| W[React + Vite SPA<br/>Vercel]
    W -->|sign in| C[Cognito<br/>user pool and groups]
    W -->|JWT| G[API Gateway]
    W -->|presigned upload| S3I[(S3<br/>images)]
    G --> A[Lambda<br/>users, zones, points, measurements]
    G --> I[Lambda<br/>inference, ONNX Runtime]
    A --> D[(DynamoDB)]
    I --> D
    I --> S3I
    I -->|model files| S3M[(S3<br/>models, private)]
```

- **Frontend.** React 18 and Vite single-page app on Vercel, with Leaflet maps, Recharts trend charts and AWS Amplify for authentication.
- **Backend.** Serverless on AWS, defined with AWS CDK (Python): Cognito for sign-in, API Gateway with a Cognito authorizer, Lambda functions for the API and for inference, DynamoDB for data, S3 for photos and model files. No servers or VPC to manage.
- **Inference.** The ONNX models are stored in a private bucket and downloaded once per Lambda cold start; the inference code uses ONNX Runtime, NumPy and Pillow only.
- **Access control.** Four operational roles (super admin, admin, technician, client), plus a public demo role, with multi-company isolation. Every request is checked on the server against the caller's role and company; clients can only read inspection data but may update their own profile. The demo role cannot write data or change its profile. The interface hides what a role cannot do, but the API is what enforces it.

## Repository layout

```
.
├── frontend/   React + Vite web app (pages, components, hooks, unit tests)
└── infra/      AWS CDK app, Lambda sources (API and inference), scripts, tests
```

Training code, dataset tooling and evaluation scripts are not part of this repository. See [frontend/README.md](frontend/README.md) and [infra/README.md](infra/README.md) for details.

## Running it yourself

The deployed system uses private cloud resources, so to run your own copy you need your own backend.

**Frontend** (Node.js 18 or later):

```bash
cd frontend
npm install
cp .env.example .env.local   # fill in the values of your own backend
npm run dev
npm test                     # unit tests
```

**Backend** (Python 3.11, the Lambda runtime; Node.js, an AWS account and AWS CDK):

```bash
cd infra
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/unit -q          # runs without AWS credentials
export PF_CORROSION_ACCOUNT=<your-account-id>   # the target account is always explicit
npx aws-cdk synth                       # builds the templates locally
```

Deploying also requires building the inference dependency layer and uploading the ONNX models to the models bucket; the model weights are not published in this repository. The full steps are in [infra/README.md](infra/README.md).

## Live demo

Open <https://computer-vision-corrosion-steel.vercel.app> and press **Ver demo**, or sign in with:

| Email | Password |
|---|---|
| `demo@example.com` | `PixelRustDemo2026` |

The demo account belongs to a separate *Demo* company holding a copy of four of the six test plates (C3-A6, C3-B2, C3-C5, C3-D7) over the 17 days of the third exposure run, 133 measurements in total. It is strictly read-only: the API rejects every write for this role, and the account cannot change its own password or profile. It cannot upload photos, so it never runs inference.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/app_dashboard_dark.jpg">
  <img alt="Dashboard of the demo account: indicators, corroded-area trend of plate C3-B2, map and measurement history" src="docs/figures/app_dashboard_light.jpg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/app_detail_dark.jpg">
  <img alt="Measurement detail: corrosion segmented in red inside the plate outline, with its estimated area and corrosion level" src="docs/figures/app_detail_light.jpg">
</picture>

## Limitations and future work

- Trained and evaluated only on flat galvanized steel plates corroded in a salt-fog chamber; other metals, painted surfaces and outdoor exposure are not covered.
- It segments brown rust. It does not measure depth or lost thickness, and it does not detect white zinc corrosion or other defects such as cracks.
- It recognizes the corrosion stages photographed in the test run, so grayish early-stage corrosion is not guaranteed to be detected.
- The area was validated only under the capture conditions of the test (lighting, distance, angle, background, water and dirt). The condition test used a single phone.
- The test plates informed an earlier architecture and input-resolution study; final test results are not fully independent.
- Labels were drawn by the team, partly from model proposals, and validation relied on one expert without laboratory measurement.
- The web app does not send automatic notifications, users cannot correct a detection, and the analysis needs an internet connection and a single cloud provider.
- The system does not predict corrosion rate or remaining service life.

Ideas worth trying: other metals and coatings, outdoor exposure, field photos, correction of detections by the user, and corrosion-rate prediction from the stored history. Forks and experiments are welcome.

## Video and report

- [PixelRust project video](https://youtu.be/s2XlFHYBuXA) (about 2 minutes).
- [Final report](docs/PixelRust_final_report_ES.pdf) (Spanish, 47 pages): problem, design, dataset, training, validation and costs in full detail.
- Archived in the [Universidad del Norte Institutional Repository](https://hdl.handle.net/10584/14577) (collection: Proyectos finales Pregrado en Ingeniería Electrónica). Please cite the work with this identifier: https://hdl.handle.net/10584/14577

## Authors and acknowledgements

- Laura Daniela Guerrero Canoles
- Jose Armando Noriega López
- Camila Rodríguez Pico

Advisor: Jairo Alberto Cardona Peña.

Thanks to the Mechanical Engineering department for running the salt-fog tests and delivering the plates and data, and to the corrosion expert who reviewed the system's results.

## License

Released under the [MIT License](LICENSE). You may use, modify and redistribute the code as long as the copyright notice is kept.
