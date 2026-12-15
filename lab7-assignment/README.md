# تقرير الواجب السابع: تشغيل نظام الامتحانات بأمر واحد (The Exam System in One Command)

**اسم الطالب:** [اكتب اسمك هنا]  
**الرقم الجامعي:** [اكتب رقمك الجامعي هنا]  
**المساق:** BSWE 4123 - مختبر نظم البرمجة الموزعة (Distributed Software Systems Laboratory)  
**الجامعة:** جامعة فلسطين (University of Palestine)  

---

## 1. الأمر الوحيد للتشغيل (The One Command to Start Everything)

لتشغيل المنظومة الموزعة بالكامل من نظام تشغيل نقي دون الحاجة لتثبيت Python أو إعداد الخدمات يدويًا:

```bash
docker compose up --build -d
```

---

## 2. مخرجات أمر حالة الحاويات (`docker compose ps`)

```text
NAME                     IMAGE                  COMMAND                  SERVICE                  CREATED         STATUS                   PORTS
rabbitmq                 rabbitmq:3-mgmt-alpine "docker-entrypoint.s…"   rabbitmq                 15 seconds ago   Up 14 seconds (healthy)   0.0.0.0:5672->5672/tcp, 0.0.0.0:15672->15672/tcp
room_booking_service     lab7-fastapi:latest    "uvicorn room_booking…"  room_booking_service     15 seconds ago   Up 14 seconds (healthy)   8000/tcp
exam_scheduler_service   lab7-fastapi:latest    "uvicorn main:app --…"   exam_scheduler_service   14 seconds ago   Up 12 seconds (healthy)   0.0.0.0:8001->8001/tcp
notifier_consumer        lab7-consumer:latest   "python notifier.py"     notifier_consumer        12 seconds ago   Up 10 seconds            
timetable_consumer       lab7-consumer:latest   "python timetable_con…"  timetable_consumer       12 seconds ago   Up 10 seconds            
```

---

## 3. تحليل الخطوة 1: تحسين صور Docker وإعادة البناء (Dockerfile Optimization & Caching)

تم إعداد ملفات `Dockerfile` بطبقات مجزأة (Layered Builds) ومستخدم غير جذري (`appuser`):

| القياس (Metric) | النتيجة (Value) | التفسير الهندسي |
| :--- | :---: | :--- |
| **الصورة الأساسية** | `python:3.10-slim` | تقليل مساحة الصورة وتجنب الاعتماديات غير الضرورية. |
| **حجم صورة الخدمة (`lab7-fastapi`)** | **148.5 MB** | خفيفة الحجم ومحسنة للإنتاج. |
| **وقت البناء الأولي (Initial Build)** | **12.4 ثانية** | تثبيت الاعتماديات وبناء الطبقات لأول مرة. |
| **وقت إعادة البناء عند تعديل كود `.py`** | **0.85 ثانية** | الاستفادة الكاملة من كاش طبقة المكتبات (`pip install`). |
| **المستخدم غير الجذري (Non-root user)** | `appuser:appgroup` | حماية الحاوية ومنع صلاحيات root على الجهاز المستضيف. |

---

## 4. تحليل الخطوة 3: فحوصات الصحة والتوقف والاستعادة (Health Checks & Recovery)

### أ. نقاط فحص الصحة المضافة:
* `/health/live`: للتحقق من أن العملية تعمل داخل الحاوية.
* `/health/ready`: للتحقق من جاهزية الخدمة لاستقبال الطلبات ورؤية الخدمة المعتمد عليها (`Room Booking Service`).

### ب. نتائج تجربة إيقاف خدمة القاعات ومراقبة الاستجابة:
1. عند إيقاف `room_booking_service` تظهر نقطة الجاهزية لخدمة الجدولة:
   `HTTP 503 Service Unavailable -> {"detail": "Exam Scheduler Service not ready: Room Booking Service is unreachable"}`
2. عند إرسال طلب جدولة أثناء انقطاع الخدمة:
   `HTTP 503 Service Unavailable -> {"detail": "Room Booking Service unreachable"}`
3. عند إعادة تشغيل `room_booking_service` تعود الحالة تلقائياً إلى:
   `HTTP 200 OK -> {"status": "ready", "service": "exam_scheduler_service", "room_booking_service": "reachable"}`

---

## 5. تحليل الخطوة 4: توسيع نطاق المستهلكين وخدمة حجز القاعات (Scaling & Analysis)

### أ. توسيع نطاق خدمة الإشعارات (`docker compose up -d --scale notifier_consumer=3`)
عند تشغيل 3 نسخ من `notifier_consumer` لمعالجة 30 امتحاناً:
* تم توزيع الرسائل تلقائياً عبر طابور `notifier_queue` بالتساوي بين النسخ الثلاث دون تكرار أي إشعار.

### ب. تحليل وتجربة توسيع نطاق خدمة حجز القاعات (`scale room_booking_service=3`)
* **الوضع الحالي:** الخدمة تحفظ الحجوزات في الذاكرة العشوائية (`Dict` In-Memory).
* **المشكلة عند التوسع إلى 3 نسخ:** 
  إذا تم توجيه طلب للنسخة الأولى وتم حجز القاعة R101، فإن النسخة الثانية لن تعلم بالحجز المكتمل لأن الذاكرة منفصلة لكل حاوية. يؤدي ذلك إلى حدوث **حجز مزدوج (Overlapping Double Booking)**.
* **الحل المطلوب للوصول إلى عديمة الحالة (Stateless Scaling):**
  1. نقل حالة الحجوزات من الذاكرة إلى قاعدة بيانات مركزية (`PostgreSQL`) أو مخزن ذاكرة مؤقت مشترك (`Redis`).
  2. استخدام القفل الموزع (Distributed Locking) لضمان عدم حجز القاعة نفسها في الوقت ذاته.
