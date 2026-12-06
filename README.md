# Дэлхийн мэдээ — монгол хураангуй

Гадаадын албан ёсны мэдээний сайтуудын RSS-ээс шинэ мэдээг татаж, Claude-аар монгол хэлээр товч
хураангуйлж, эх сурвалжийн холбоостой статик сайт үүсгэнэ.

## Ажиллах зарчим
1. `sources.json` дахь RSS-үүдээс шинэ мэдээ татна (30 минут тутам, GitHub Actions).
2. Шинэ мэдээ бүрийг Claude 3–5 өгүүлбэрийн монгол хураангуй, гарчиг, ангилал болгоно.
3. `data/articles.json`-д хадгалж, `docs/` хавтсанд сайт үүсгээд GitHub Pages-д нийтэлнэ.

## Тохиргоо (GitHub)
1. Энэ хавтсыг GitHub repo болгож push хийнэ.
2. Settings → Secrets → Actions → `ANTHROPIC_API_KEY` нэмнэ.
3. Settings → Pages → Source: **GitHub Actions**.
4. Actions → "Мэдээ шинэчлэх" → Run workflow.

## Тохируулах хувьсагчид (заавал биш)
- `NEWS_MODEL` (анхдагч `claude-opus-5-5`; хямд хувилбар `claude-haiku-5-5`)
- `MAX_NEW_PER_RUN` (25), `MAX_PER_SOURCE` (6), `SITE_TITLE`

## Дотооддоо турших
```
pip install -r requirements.txt
python build.py --demo      # API-гүйгээр жишээ
python build.py             # бодит (ANTHROPIC_API_KEY хэрэгтэй)
```
