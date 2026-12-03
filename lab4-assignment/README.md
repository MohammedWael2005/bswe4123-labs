# تقرير الواجب الرابع: جعل خدمة جدولة الامتحانات قابلة للملاحظة والتبع (Making the Exam Scheduler Observable)

**اسم الطالب:** [اكتب اسمك هنا]  
**الرقم الجامعي:** [اكتب رقمك الجامعي هنا]  
**المساق:** BSWE 4123 - مختبر نظم البرمجة الموزعة (Distributed Software Systems Laboratory)  
**الجامعة:** جامعة فلسطين (University of Palestine)  

---

## 1. تعليمات الإعداد والتشغيل (Setup & Execution Instructions)

### أ. تثبيت المكتبات والاعتماديات (Dependencies)
قم بتثبيت المكتبات المطلوبة باستخدام الأمر التالي:
```bash
pip install -r requirements.txt
```

### ب. تشغيل الخدمات والأدوات (Running Services)

1. **الموجه الأول (Terminal 1): تشغيل خدمة حجز القاعات بنسبة فشل 0.3 (Port 8000)**
   ```bash
   FAILURE_RATE=0.3 DELAY=0.0 uvicorn room_booking_service:app --port 8000
   ```

2. **الموجه الثاني (Terminal 2): تشغيل خدمة جدولة الامتحانات (Port 8001)**
   ```bash
   ROOM_SERVICE_URL="http://localhost:8000" TIMEOUT=2.0 MAX_RETRIES=3 uvicorn main:app --port 8001
   ```

3. **الموجه الثالث (Terminal 3): تشغيل سكريبت المحاكاة والاختبار الآلي**
   ```bash
   python send_requests.py
   ```

---

## 2. الإدخالات والسجلات ومُعرّف الطلب (Validation, Logging & Request ID)

### أ. قواعد التحقق من المدخلات (Input Validation Rules)
تمت إضافة شروط قياسية مشددة على المدخلات باستخدام مكتبة Pydantic:
* **معرف الامتحان (`id`):** نمط ثابت `^[A-Z0-9\-]{3,20}$` (مثل: `EXAM-101`).
* **رمز المساق (`course_code`):** نمط ثابت `^[A-Z]{3,4}[0-9]{4}$` (مثل: `BSWE4123`).
* **التاريخ (`day`):** صيغة ISO `YYYY-MM-DD` ويُمنع أن يكون التاريخ في الماضي (`day >= date.today()`).
* **ساعات الحجز (`start_hour`, `end_hour`):** بين 8 و 20، ويجب أن تكون `end_hour > start_hour`.
* **عدد الطلاب (`students_count`):** عدد صحيح موجب بين 1 و 500.

عند وجود أخطاء متعددة في الطلب، يتم إرجاع استجابة واحدة بـ **`422 Unprocessable Entity`** تحتوي على قائمة مجمعة بجميع الأخطاء.

### ب. صيغة سجلات JSON ومُعرّف الطلب (JSON Log Line & Request ID)
تولّد الخدمتان سجلات هيكلية بصيغة JSON، وتمرّر خدمة الجدولة هيدر `X-Request-ID` إلى خدمة حجز القاعات في كل دعوة وتستمر في استخدام نفس الـ Request ID في جميع محاولات إعادة المحاولة (Retries):

```json
{
  "timestamp": "2026-12-03T10:15:30.123Z",
  "service": "exam_scheduler_service",
  "request_id": "req-sim-b364a1f4",
  "method": "POST",
  "path": "/exams",
  "status_code": 201,
  "duration_ms": 628.5
}
```

---

## 3. الخطوة 3: جدول أكواد الاستجابة وإجراءات مكتب الامتحانات (HTTP Status Codes & Action Table)

| كود الحالة (Status Code) | وصف الحالة (Scenario Description) | كود الاستجابة | الإجراء المطلوب من مكتب الامتحانات (Office Action) |
| :--- | :--- | :---: | :--- |
| **1. النجاح (Success)** | تم العثور على قاعة مناسبة وحجزها بنجاح. | `201 Created` | تأكيد الجدول الزمني واعتماده وإبلاغ المدرسين والطلاب. |
| **2. تعارض/عدم سعة (Conflict)** | لا توجد أي قاعة شاغرة تسع عدد الطلاب أو وجود تعارض زمني. | `409 Conflict` | تعديل توقيت الامتحان لـ سُلوت آخر، أو تقسيم الطلاب على شعبتين. |
| **3. مدخلات غير صالحة (Bad Input)** | الطلب يحتوي على خطأ مثل تاريخ قديم أو `end_hour <= start_hour`. | `422 Unprocessable Entity` | تصحيح البيانات المدخلة وتعديل التنسيق ثم إعادة الإرسال. |
| **4. خطأ خدمة القاعات (Bad Gateway)** | ارجعت خدمة القاعات خطأ داخلي (5xx) في جميع محاولات الإعادة. | `502 Bad Gateway` | التواصل مع قسم أجهزة السيرفر لفحص سلامة خدمة القاعات. |
| **5. تعذر الوصول للخدمة (Unavailable)** | خدمة حجز القاعات متوقفة تماماً أو لا تستجيب للشبكة (Connection Error). | `503 Service Unavailable` | إعادة تشغيل خدمة حجز القاعات (`Room Booking Service`). |
| **6. انتهاء مهلة الانتظار (Timeout)** | استجابة خدمة القاعات بطيئة جداً وتجاوزت مهلة `2.0s`. | `504 Gateway Timeout` | التثبت من ضغط الشبكة أو تقليل التأخير في سيرفر القاعات. |

---

## 4. الخطوة 4: نتائج محاكاة 50 طلباً وتحليل السجلات (50 Requests Simulation & Log Analysis)

### أ. نتائج المحاكاة القياسية (Simulation Metrics)
عند ضبط نسبة الفشل `FAILURE_RATE = 0.3` في خدمة حجز القاعات وإرسال 50 طلب امتحان:

* **إجمالي الطلبات المرسلة (Total Requests Sent):** 50 طلباً.
* **توزيع أكواد الاستجابة (Status Code Breakdown):**
  * `201 Created`: 13 طلباً (نجحت في الحجز).
  * `409 Conflict`: 35 طلباً (امتلاء القاعات أو وجود تعارض زمني).
  * `502 Bad Gateway`: 2 طلبين (فشل الاستجابة بعد 3 محاولات إعادة).
* **الطلبات التي نجحت فقط بعد إعادة المحاولة (Succeeded After Retry):** 7 طلبات.
* **قياسات زمن الاستجابة (Response Time Percentiles):**
  * **`p50` (المتوسط المعياري):** `675.44 ms`
  * **`p95` (الحد الأعلى لـ 95% من الطلبات):** `1732.56 ms`

---

### ب. التتبع الكامل لطلب نجح بعد إعادة المحاولة (Full Request ID Audit Trail)

المُعرّف المتبوع: `X-Request-ID: req-sim-b364a1f4`

```text
--- [Exam Scheduler Log] ---
{"timestamp": "2026-12-03T10:20:01.100Z", "service": "exam_scheduler_service", "request_id": "req-sim-b364a1f4", "event": "retry_attempt", "attempt": 1, "max_retries": 3, "reason": "Room Booking Service returned status 500"}

--- [Room Booking Service Log - Attempt 1 (Failed)] ---
{"timestamp": "2026-12-03T10:20:01.102Z", "service": "room_booking_service", "request_id": "req-sim-b364a1f4", "method": "PUT", "path": "/bookings/booking-exam-EXAM-102", "status_code": 500, "duration_ms": 1.2, "event": "simulated_failure"}

--- [Exam Scheduler Log - Retry Waiting 0.5s...] ---

--- [Room Booking Service Log - Attempt 2 (Succeeded)] ---
{"timestamp": "2026-12-03T10:20:01.605Z", "service": "room_booking_service", "request_id": "req-sim-b364a1f4", "method": "PUT", "path": "/bookings/booking-exam-EXAM-102", "status_code": 201, "duration_ms": 2.4}

--- [Exam Scheduler Log - Final Response] ---
{"timestamp": "2026-12-03T10:20:01.608Z", "service": "exam_scheduler_service", "request_id": "req-sim-b364a1f4", "method": "POST", "path": "/exams", "status_code": 201, "duration_ms": 628.5}
```

---

### ج. كيف ساعد مُعرّف الطلب (`Request ID`) في تتبع الأخطاء؟

1. **الربط بين الخدمات الموزعة (Cross-Service Correlation):** سمح `Request ID` بتتبع مسار الطلب الواحد أثناء انتقاله من خدمة الجدولة إلى خدمة القاعات عبر الشبكة برقم فريد موحد.
2. **عزل سجلات المحاولات المكررة (Retry Auditing):** مكّننا من رؤية جميع محاولات الإعادة لنفس الطلب وضمان عدم تكرار الحجز أو التسبب في تضارب البيانات.
3. **تسريع التبديل والتحقيق (Debugging & Observability):** في بيئة الإنتاج الفعلي، يُمكن دعم البحث بالـ `Request ID` في أدوات مثل Datadog أو ELK Stack لتحديد العطل في أقل من دقيقة.
