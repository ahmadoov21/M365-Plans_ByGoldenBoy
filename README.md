# M365 Security Licensing Matrix

موقع بيعرض الفروقات الأمنية بين رخص Microsoft 365 والإضافات تبعها، وبيتحدث كل يوم الساعة 7 الصبح بتوقيت الرياض.

**المصدر:** الـ CSV الرسمي اللي Microsoft بتنشره مع مقال Microsoft Learn
*Product names and service plan identifiers for licensing*.
السكربت بيرفض أي رابط مش على `microsoft.com`، حتى لو صار redirect.

## التشغيل
1. اعمل repo جديد على GitHub وارفع عليه كل الملفات اللي هون.
2. من **Settings → Pages**، اختار **Source: Deploy from a branch**، وبعدها **Branch: main** والمجلد **/docs**.
3. من **Actions**، شغّل **Daily update - M365 Security Matrix** بزر **Run workflow** مرة وحدة.
4. بعد دقيقة الموقع بيصير شغال على `https://<username>.github.io/<repo>/`.

أول تشغيل بيكون baseline. من التشغيل اللي بعده بتبلش التغييرات تنسجل بقسم "آخر التغييرات".

## التعديل
كل الإعدادات موجودة بـ `config/config.json`:
- `columns`: الرخص والإضافات اللي بتطلع كأعمدة. اكتب الـ String_Id، أو `re:<regex>` على اسم المنتج.
- `categories`: الفئات الأمنية، والـ regex اللي بيصنّف كل service plan.
- `descriptions`: شرح كل service plan، يعني "شو بتشمل".
- `legend`: الاختصارات.

إذا عمود ما لقى الـ SKU تبعه بالـ CSV، بيطلع تحذير فوق بالموقع وما بيوقف التحديث.

## تجربة محلية
```bash
python tools/build.py                  # بيحمّل من Microsoft
python tools/build.py --csv local.csv  # من نسخة محلية
```
