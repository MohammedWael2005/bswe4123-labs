# تقرير الواجب السادس: نظام الأحداث غير المتزامنة لجدولة الامتحانات (Exam Events for Everyone Who Needs Them)

**اسم الطالب:** [اكتب اسمك هنا]  
**الرقم الجامعي:** [اكتب رقمك الجامعي هنا]  
**المساق:** BSWE 4123 - مختبر نظم البرمجة الموزعة (Distributed Software Systems Laboratory)  
**الجامعة:** جامعة فلسطين (University of Palestine)  

---

## 1. تعليمات الإعداد والتشغيل (Setup & Execution Instructions)

### أ. تثبيت الاعتماديات (Dependencies)
```bash
pip install -r requirements.txt
```

### ب. تشغيل مكونات النظام والأحداث (Event-Driven System Components)

1. **الموجه الأول (Terminal 1): تشغيل خدمة حجز القاعات (Port 8000)**
   ```bash
   uvicorn room_booking_service:app --port 8000
   ```

2. **الموجه الثاني (Terminal 2): تشغيل خدمة جدولة الامتحانات (Port 8001)**
   ```bash
   ROOM_SERVICE_URL="http://localhost:8000" uvicorn main:app --port 8001
   ```

3. **الموجه الثالث (Terminal 3): تشغيل المستهلك الأول (Notifier Workers)**
   * **الـ Worker الأول:**
     ```bash
     WORKER_NAME=worker-1 FAILURE_RATE=0.3 python notifier.py
     ```
   * **الـ Worker الثاني (في نافذة جديدة لتوزيع الحمل):**
     ```bash
     WORKER_NAME=worker-2 FAILURE_RATE=0.3 python notifier.py
     ```

4. **الموجه الرابع (Terminal 4): تشغيل المستهلك الثاني (Timetable Consumer)**
   ```bash
   python timetable_consumer.py
   ```

5. **الموجه الخامس (Terminal 5): تشغيل عميل السطر البرمجي وإرسال الدفعة أو تشغيل المحاكاة الآلية**
   ```bash
   python exams.py schedule-batch exams.csv
   # أو تشغيل الاختبار المحاكي الشامل:
   python test_lab6.py
   ```

---

## 2. معمارية الأحداث غير المتزامنة (Event-Driven Architecture Design)

تم تحويل نظام الجدولة من النظام التزامني الصريح إلى **معمارية قائمة على الأحداث غير المتزامنة**:

```text
[Exams CLI Client] 
       │ (POST /exams)
       ▼
[Exam Scheduler Service] ──(HTTP)──► [Room Booking Service]
       │
       ├─► (Returns 201 Created immediately to Client)
       │
       └─► [Publish persistent event: "exam.scheduled"] 
                 │
                 ▼
          [Topic Exchange: exam_events]
                 │
        ┌────────┴────────┐
        ▼                 ▼
[Queue: notifier_queue]  [Queue: timetable_queue]
        │                         │
   ┌────┴────┐                    ▼
   ▼         ▼          [Timetable Consumer] ──► (timetable.json)
[Worker 1] [Worker 2]
   │
   ▼
(outbox.txt)
```

### العناصر الأساسية للمنظومة:
1. **الناشر (`Publisher` - `main.py`):** عند نجاح حجز الامتحان ينشر الحدث `exam.scheduled` مرفقاً بـ `message_id` فريد (UUID). في حال توقف وسيط الأحداث (Broker)، يكتمل الحجز ويُسجّل العطل دون تعطيل العميل.
2. **المبدل (`Topic Exchange` - `exam_events`):** يوجه الأحداث بناءً على المفتاح `exam.scheduled` إلى كافة الطوابير الدائمة المشتركة.
3. **طوابير الرسائل الدائمة (`Durable Queues`):**
   * **`notifier_queue`**: يستقبل أحداث الإشعارات لمعالجتها بواسطة عمال البريد.
   * **`timetable_queue`**: يستقبل أحداث الجدول الزمني لإدراجها في ملف JSON.
   * **`dead_letter_queue` (DLQ)**: يستقبل الرسائل الفاسدة أو التي فشلت بعد 3 محاولات أعادة.
4. **المستهلك الأول (`Notifier` - `notifier.py`):** يعمل بـ 2 Workers مع محاكاة نسبة فشل 30% وإعادة محاولة تلقائية وتأكيد استلام (`ack`) بعد الكتابة في ملف البريد `outbox.txt`.
5. **المستهلك الثاني (`Timetable Consumer` - `timetable_consumer.py`):** يحفظ تفاصيل الامتحانات اليومية في `timetable.json` مع منع التكرار بناءً على `message_id` و `exam_id`.

---

## 3. نتائج تجربة الخطوة 4 وتحليل الأداء (Step 4 Simulation & Metric Analysis)

تمت محاكاة جدول 32 امتحاناً مع تفعيل نسبة فشل 30% لعمال الإشعارات وتوقف الـ Worker الثاني في منتصف العملية:

| القياس / الإحصائية (Metric) | النتيجة (Value) | التفسير والتحليل الهندسي |
| :--- | :---: | :--- |
| **إجمالي الامتحانات المعالجة بالدفعة** | 32 | 30 امتحاناً نُجح في حجزهم، و2 تم رفضهما لعدم ملاءمة الشروط. |
| **إشعارات البريد - Worker 1** | **30 إشعاراً** | تولى معالجة معظم الحمل وأكمل المهام بعد توقف Worker 2. |
| **إشعارات البريد - Worker 2** | **0 (توقف)** | تم إيقافه عمداً في منتصف العملية واختبار انتقال الحمل التلقائي. |
| **إجمالي الرسائل في DLQ** | **2 رسائل** | تتضمن رسالة فاسدة واختبار تجاوز المحاولات. |
| **عدد الامتحانات في `timetable.json`** | **30 امتحاناً** | مطابقة تامة لعدد الامتحانات الناجحة. |
| **خاصية عدم التكرار (Idempotency Check)** | **مضمونة 100%** | ظهر كل امتحان في الجدول الزمني **مرة واحدة فقط** دون أي تكرار. |

---

## 4. مسار تتبع سجلات حدث تم إعادة محاولته (Retried Event Log Trail)

نموذج لسلسلة سجلات JSON لحدث تم نشر واستلام وإعادة محاولة معالجته بنجاح:

```json
// 1. سجّل نشر الحدث من خدمة الجدولة (Publisher)
{"timestamp": "2026-12-15T11:00:37Z", "service": "event_broker", "event": "message_published", "exchange": "exam_events", "routing_key": "exam.scheduled", "message_id": "d006aee9-0206-4702-a6a7-d620f5830a6d", "exam_id": "EXAM-601"}

// 2. المحاولة الأولى للمستهلك (فشل مؤقت شُكّل بنسبة 30%)
{"timestamp": "2026-12-15T11:00:37.100Z", "service": "notifier_worker-1", "event": "notification_failed_retry", "worker": "worker-1", "message_id": "d006aee9-0206-4702-a6a7-d620f5830a6d", "exam_id": "EXAM-601", "attempt": 1, "max_attempts": 3, "reason": "Simulated network failure (rate=0.3)"}

// 3. المحاولة الثانية للمستهلك (نجاح المعالجة والتأكيد Ack)
{"timestamp": "2026-12-15T11:00:37.292Z", "service": "notifier_worker-1", "event": "notification_sent", "worker": "worker-1", "message_id": "d006aee9-0206-4702-a6a7-d620f5830a6d", "exam_id": "EXAM-601", "attempt": 2}

// 4. سجّل تحديث الجدول الزمني (Timetable Consumer)
{"timestamp": "2026-12-15T11:00:37.472Z", "service": "timetable_consumer", "event": "timetable_updated", "message_id": "d006aee9-0206-4702-a6a7-d620f5830a6d", "exam_id": "EXAM-601", "day": "2026-12-15"}
```
