# PixelRust web app

Single-page application for [PixelRust](../README.md): upload photos of galvanized steel plates, see the corrosion percentage and level with the segmentation drawn over the photo, and follow each plate over time.

## Stack

- React 18 and Vite 5
- React Router 7 (routes are lazy-loaded per page)
- AWS Amplify 6 (Cognito sign-in)
- Leaflet and React Leaflet (maps), Recharts (trend charts), exifr (photo EXIF data)
- Tests with the Node.js built-in runner (`node --test`)

## Scripts

```bash
npm install
npm run dev       # development server
npm run build     # production build in dist/
npm run preview   # serve the production build locally
npm test          # unit tests
```

## Environment variables

Copy `.env.example` to `.env.local` and fill in the values of your own backend (see [../infra](../infra/README.md)). They are read at build time, so changing them requires a rebuild.

| Variable | Meaning |
|---|---|
| `VITE_API_URL` | Base URL of the REST API |
| `VITE_COGNITO_USER_POOL_ID` | Cognito user pool ID |
| `VITE_COGNITO_CLIENT_ID` | Cognito app client ID (public client, no secret) |
| `VITE_AWS_REGION` | AWS region of the backend |

## Structure

```
src/
  auth/         session context, protected and role-gated routes, Amplify setup
  pages/        one component per route (dashboard, upload, gallery, points, zones, users, settings)
  components/   reusable UI (maps, charts, gallery, upload queue, dialogs)
  hooks/        data fetching and state (measurements, users, companies, uploads)
  lib/          pure logic (dates, gallery folders, upload manager, API client) with unit tests next to the code
  layouts/      application shell with the sidebar
```

## Roles and route gating

The user's role comes from their Cognito group: super admin, admin, technician, client or demo. Clients have read-only access to inspection data but may update their own profile; the public demo role cannot write data or change its profile. `RoleRoute` hides pages a role cannot use (for example, clients cannot upload and only super admins manage zones). This is a usability layer only: the API repeats every permission check on the server and is the source of truth.

## Deployment

The app is a static build, deployed on Vercel as an independent project:

1. Import the repository and set the root directory to `frontend`.
2. Keep the Vite framework preset (`vercel.json` already sets the build command, the output directory and the rewrite to `index.html` needed by client-side routing).
3. Define the four environment variables above in the project settings.
4. Deploy. Vercel builds the production branch on each push.
