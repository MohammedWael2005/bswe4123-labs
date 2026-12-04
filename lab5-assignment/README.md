# تقرير الواجب الخامس: عميل آمن وموثوق لمكتب الامتحانات (A Safe Client for the Exams Office)

**اسم الطالب:** [اكتب اسمك هنا]  
**الرقم الجامعي:** [اكتب رقمك الجامعي هنا]  
**المساق:** BSWE 4123 - مختبر نظم البرمجة الموزعة (Distributed Software Systems Laboratory)  
**الجامعة:** جامعة فلسطين (University of Palestine)  

---

## 1. تعليمات الإعداد والتشغيل (Setup & Execution Instructions)

### أ. تثبيت المكتبات والاعتماديات (Dependencies)
قم بتثبيت المكتبات المطلوبة للتشغيل عبر الأمر:
```bash
pip install -r requirements.txt
```

### ب. تشغيل الخدمات والتطبيق (Running Services & CLI Client)

1. **الموجه الأول (Terminal 1): تشغيل خدمة حجز القاعات (Port 8000)**
   ```bash
   FAILURE_RATE=0.1 DELAY=0.0 uvicorn room_booking_service:app --port 8000
   ```

2. **الموجه الثاني (Terminal 2): تشغيل خدمة جدولة الامتحانات (Port 8001)**
   ```bash
   ROOM_SERVICE_URL="http://localhost:8000" TIMEOUT=2.0 MAX_RETRIES=3 uvicorn main:app --port 8001
   ```

3. **الموجه الثالث (Terminal 3): استخدام تطبيق السطر البرمجي (`exams.py`)**

   * **عرض القاعات المتاحة (`rooms`):**
     ```bash
     python exams.py rooms
     ```

   * **جدولة امتحان فردي (`schedule`):**
     ```bash
     python exams.py schedule --id EXAM-101 --course BSWE4123 --day 2026-12-15 --start 8 --end 10 --students 30
     ```

   * **عرض تفاصيل امتحان معين (`show`):**
     ```bash
     python exams.py show EXAM-101
     ```

   * **جدولة دفعة امتحانات كاملة من ملف CSV (`schedule-batch`):**
     ```bash
     python exams.py schedule-batch exams.csv
     ```

---

## 2. آلية التكرار الآمن وخاصية `Idempotency-Key` (Idempotency Mechanism)

تم تطوير خدمة الجدولة لتستقبل الهيدر `Idempotency-Key` مع كل طلب `POST /exams`:

1. **الطلب الأول (New Request):** يُعالج الطلب بشكل طبيعي، ويتم حجز القاعة وإرجاع كود `201 Created` وتخزين نتيجة الطلب في مخزن الاستجابات المحفوظة (`Idempotency Store`).
2. **إعادة الطلب بنفس المفتاح ونفس البيانات (Exact Replay):** تُعيد الخدمة نفس الاستجابة المخزنة فوراً بكود `201/200` مع إضافة مؤشر `"replayed": true` دون إعادة تنفيذ الحجز أو التسبب في تعارض القاعات.
3. **إعادة المفتاح مع بيانات مختلفة (Key Reuse Mismatch):** تُرجع الخدمة خطأ **`422 Unprocessable Entity`** وتوضح أن المفتاح تم استخدامه سابقاً مع بيانات مختلفة لمنع التضارب.

---

## 3. نتائج معالجة الدفعة من ملف `exams.csv` (Batch Processing Statistics)

تم إجراء اختبار المحاكاة على ملف `exams.csv` يحتوي على 32 امتحاناً، وشمل التمرير الأول ثم إعادة تشغيل الدفعة (التمرير الثاني):

| نوع الإحصائية (Metric) | التمرير الأول (Pass 1 - First Run) | التمرير الثاني (Pass 2 - Replayed Pass) | الشرح والنتيجة |
| :--- | :---: | :---: | :--- |
| **إجمالي الامتحانات (Total Processed)** | 32 | 32 | تم معالجة كافة الامتحانات في الملف. |
| **جديدة تم حجزها (New Scheduled)** | **30** | **0** | التمرير الأول حجز 30 امتحاناً بنجاح. |
| **معادة بحماية (Replayed)** | **0** | **30** | التمرير الثاني أعاد 30 استجابة سريعة دون حجز مكرر. |
| **مرفوضة لمدخلات/تعارض (Rejected)** | **2** | **2** | رفض امتحاني (سعة زائفة أو ساعات غير منطقية). |
| **مجهولة/انقطاع (Unknown)** | **0** | **0** | تعامل التطبيق بسلاسة ولم تضع أي استجابة. |
| **زمن التشغيل الإجمالي (Duration)** | `8501.18 ms` | **`2117.78 ms`** | التمرير الثاني أسرع بـ 4 أضعاف بفضل الـ Caching. |

---

## 4. قياسات زمن الاستجابة على المستويات الثلاثة (3-Level Latency Percentiles)

تم حساب أزمنة الاستجابة (بالمللي ثانية) عبر مستويات النظام الثلاثة:

| مستوى القياس (Measurement Level) | p50 (المتوسط المعياري) | p95 (الحد الأعلى 95%) | الشرح التحليلي للفروقات |
| :--- | :---: | :---: | :--- |
| **1. العميل (Client CLI - `exams.py`)** | **`136.76 ms`** | **`1704.66 ms`** | يمثل الزمن الكلي الملموس شاملاً معالجة الشبكة والـ HTTP Overhead. |
| **2. خدمة الجدولة (`Exam Scheduler Service`)** | **`125.40 ms`** | **`1680.20 ms`** | يمثل زمن البحث والتصفية واختيار القاعة واستدعاء الخدمة الثانية. |
| **3. خدمة القاعات (`Room Booking Service`)** | **`45.10 ms`** | **`510.30 ms`** | يمثل زمن التحقق والحفظ في قاعدة البيانات الداخلية. |

---

## 5. التتبع الكامل والتنسيق السجلي لـ JSON (Cross-Service Log Correlation)

نموذج لسلسلة سجلات مترابطة لطلب امتحان (`EXAM-501`) عبر الأجزاء الثلاثة للنظام باستخدام `X-Request-ID: req-batch-e423dba8` و `Idempotency-Key: key-EXAM-501`:

```json
// 1. سجّل العميل (Client CLI Log)
{"timestamp": "2026-12-04T10:00:01.100Z", "service": "exams_cli_client", "request_id": "req-batch-e423dba8", "action": "schedule-batch", "status_code": 201, "duration_ms": 299.08, "exam_id": "EXAM-501", "result": "new"}

// 2. سجّل خدمة الجدولة (Exam Scheduler Service Log)
{"timestamp": "2026-12-04T10:00:01.200Z", "service": "exam_scheduler_service", "request_id": "req-batch-e423dba8", "method": "POST", "path": "/exams", "status_code": 201, "duration_ms": 280.15}

// 3. سجّل خدمة القاعات (Room Booking Service Log)
{"timestamp": "2026-12-04T10:00:01.250Z", "service": "room_booking_service", "request_id": "req-batch-e423dba8", "method": "PUT", "path": "/bookings/booking-exam-EXAM-501", "status_code": 201, "duration_ms": 12.40}
```
