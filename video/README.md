# סרטון ההדגמה

הסרטון שמוגש, 2:34 דקות. הקריינות, הכתוביות, הכרטיסים וההתקרבויות כתובים ב-`public/video.json`, ומה שהמערכת עושה בכל סצנה כתוב ב-`capture.actions.mjs`.

צריך Node 20 ומעלה ו-ffmpeg. מפעילים את המערכת במצב הדגמה על מסד נתונים חדש, מחכים כחצי דקה לטיוטות, ואז בתיקייה הזו:

```bash
npm i && npx playwright install chromium
node make.mjs prepare
node make.mjs capture http://127.0.0.1:8000
node make.mjs render
node make.mjs check
```

התוצאה: `out/video.mp4`.

**לא נמצאים ב-git:** צילומי המסך (`public/clips`, נוצרים ב-`capture`) והמוזיקה (`public/music/bed.mp3`, נוצרה ב-Gemini). כדי להרכיב בלי מוזיקה, כותבים `"music": null` ב-`public/video.json`.

הקול: ElevenLabs, מודל Eleven v4, הקול Yanai.
