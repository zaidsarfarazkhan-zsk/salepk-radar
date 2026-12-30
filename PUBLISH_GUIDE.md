# SalePK Radar — Full Publishing Guide (Web, PWA, Play Store & App Store)

Yeh guide aap ko **100% control apne paas rakhte hue** SalePK app ko har jagah publish karne ke liye tayyar ki gayi hai.

---

## Step 1: Cloud Backend Live Karein (Owner Control ke Sath)

1. `/home/antigravity/pk-sales-tracker` folder ko apne **private ya public GitHub repository** mein push karein.
2. Apne **Render.com** (ya **Railway.app**) account mein login karein aur GitHub repo connect karein.
   - Render ke liye `render.yaml` ready hai (Blueprint deploy).
   - Railway ke liye `railway.json` + `Dockerfile` ready hai.
3. Environment variables set karein:
   - `SALEPK_DB_PATH=/data/salepk.db` (Persistent Volume `/data` par mount karein)
   - `SALEPK_OWNER_EMAIL=aapki-email@gmail.com` (**sirf yeh email Owner/Admin hoga!**)
   - `SALEPK_ADMIN_KEY=<strong-random-secret>` (optional automation key)
   - `SALEPK_SYNC_INTERVAL_MINUTES=60`
4. Deploy ke baad aapko live HTTPS URL mil jayega, maslan: `https://salepk.yourdomain.com`.
5. Apni `SALEPK_OWNER_EMAIL` se Sign Up / Login karein — aapko **Owner Control** tab mil jayega jahan se aap:
   - Registered users dekh sakte hain
   - Koi bhi offline mall / shop sale manually post kar sakte hain
   - Expired sales delete kar sakte hain
   - `Sync Live Sales` manually chala sakte hain

*(Note: Normal users sirf browse, filter, save deals, aur alerts bana sakte hain — woh sync ya deals delete nahi kar sakte.)*

---

## Step 2: Instant Mobile Install (PWA — Free, No Store Needed)

Backend live hote hi aapki app already **PWA (Progressive Web App)** hai:
- `static/manifest.json`
- `static/sw.js`
- `static/icons/icon-192.png`, `icon-512.png`, `apple-touch-icon.png`

Android Chrome aur iPhone Safari par live URL khol kar **"Add to Home Screen" / "Install App"** dabayein — aapka emerald green SalePK icon phone par real app ki tarah aa jayega!

---

## Step 3: Google Play Store par Publish Karein (Android `.aab`)

1. **Google Play Console** account apni Google ID se banayein (one-time \$25 fee + ID verification).
2. `mobile/capacitor.config.json` khol kar `REPLACE_WITH_YOUR_LIVE_DOMAIN` ko apne live HTTPS URL se replace karein.
3. Apne PC par (Node.js + Android Studio ke sath):
   ```bash
   cd mobile
   npm install
   npx cap add android
   npx cap sync
   npx cap open android
   ```
4. Android Studio mein **Build → Generate Signed Bundle / APK → Android App Bundle (`.aab`)**.
   - Apna keystore (`upload-key.jks`) khud safe rakhein — **yeh hi aapka permanent Play Store control hai**.
5. Icon upload karein: `store-assets/playstore-icon-512.png`.
6. **Play Console → Create App → Upload `.aab`**. (Naye personal accounts ke liye Google closed testing mein 12 testers × 14 days require karta hai.)

---

## Step 4: Apple App Store par Publish Karein (iPhone `.ipa`)

1. **Apple Developer Program** join karein apni Apple ID se (\$99/year + ID verification).
2. Mac (Xcode) par ya cloud macOS builder (**Codemagic** / **Expo EAS** / **GitHub Actions macOS**) se:
   ```bash
   cd mobile
   npm install
   npx cap add ios
   npx cap sync
   npx cap open ios
   ```
3. Xcode mein apna Apple Team / Bundle ID (`pk.salepk.app`) select karein, icon `store-assets/appstore-icon-1024.png` lagayein.
4. **Product → Archive → Distribute App → App Store Connect**.
5. App Store Connect mein screenshots + Privacy Policy link add karke **Submit for Review** karein.

---

## Store Assets Already Included
- `store-assets/playstore-icon-512.png` (512×512 PNG — Google Play ready)
- `store-assets/appstore-icon-1024.png` (1024×1024 PNG — Apple App Store ready)
- `static/icons/icon-192.png`, `icon-512.png`, `apple-touch-icon.png`, `favicon-64.png`
