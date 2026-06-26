# Promotion-ETC-Procese

โปรแกรมจับคู่รายการผ่านทาง (Toll Transactions) กับทะเบียนที่ลงทะเบียนโปรโมชัน
โดยใช้ **PAN** เป็นกุญแจในการ map แล้วบันทึกรายการที่จับคู่ได้ลงตาราง `PROMOTION_TOLL`

---

## ภาพรวมการทำงาน (Flow)

```
Toll_DB ──get_Toll_Transactions──► transactions (PAN_NO, DMTPX_ID, ...)
Promotion_DB ──get_Promotion_Register──► promotions (PAN_NO สถานะ A)
                              │
              match by PAN (normalize: strip + lower)
                              ▼
Promotion_DB ──insert_Toll_Transactions──► PROMOTION_TOLL (per-row commit, ข้ามถ้า TRANS_NO ซ้ำ)
Toll_DB ──update_Toll_Transactions──► ปั๊ม DMTPX_PROMOTION_DATE = getdate()
```

1. **`get_Toll_Transactions`** — ดึงรายการผ่านทางจาก Toll DB (เฉพาะ `DMTPX_PROMOTION_DATE IS NULL`)
2. **`get_Promotion_Register`** — ดึง PAN ที่ลงทะเบียนโปรโมชัน (สถานะ `A`)
3. **`match_transactions_by_pan`** — จับคู่ด้วย PAN แบบ normalize (strip + lower) ผ่าน lookup set
4. **`insert_Toll_Transactions`** — เพิ่มรายการที่จับคู่ได้ลง `PROMOTION_TOLL` (commit ทีละแถว, ข้าม `TRANS_NO` ที่มีอยู่แล้ว)
5. **`update_Toll_Transactions`** — ปั๊ม `DMTPX_PROMOTION_DATE = getdate()` ในรายการที่ผ่านขั้น insert แล้ว เพื่อไม่ให้ถูกดึงซ้ำรอบถัดไป

> รายการที่ match แต่ insert ล้มเหลว (ไม่ใช่กรณีซ้ำ PK) จะ **ไม่ถูก mark** เพื่อให้ระบบดึงมา retry ในรอบถัดไป (กันข้อมูลหาย)

---

## ความต้องการของระบบ (Requirements)

- **Python 3.9+**
- **ODBC Driver** สำหรับ SQL Server (เช่น *ODBC Driver 17/18 for SQL Server*) ติดตั้งบนเครื่องที่รัน
- Python packages ตาม [`requirements.txt`](requirements.txt):
  - `pyodbc` — เชื่อมต่อ SQL Server
  - `loguru` — ระบบ log
  - `cryptography` — เข้ารหัสค่า secret ใน config

```bash
pip install -r requirements.txt
```

---

## การตั้งค่า (Configuration)

เมื่อรันครั้งแรก โปรแกรมจะสร้างไฟล์ `Promotion-ETC-Procese_config.json` ขึ้นอัตโนมัติ
(วางอยู่ข้างไฟล์โปรแกรม / ข้าง executable) จากนั้นแก้ค่าให้ตรงกับสภาพแวดล้อมจริง

| Key | ความหมาย |
|-----|----------|
| `Toll_DB` / `Promotion_DB` | ข้อมูลเชื่อมต่อ DB (`DB_SERVER`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`, `ODBC_Driver`) |
| `Toll_DB.QUERY_LIMIT` | จำนวนรายการสูงสุดต่อรอบ (default 100) |
| `Toll_DB.Back_date` | ดึงย้อนหลังกี่วัน (default 7) |
| `Toll_DB.Start_Date` | ดึงเฉพาะรายการหลังวันที่นี้ |
| `RETRY_INTERVAL` | หน่วงเวลา (วินาที) ระหว่างแต่ละรอบ |
| `Dry_Run` | `true` = รันรอบเดียวและ export CSV แทนการเขียน DB |
| `Dry_Run_Path` | โฟลเดอร์เก็บไฟล์ CSV ของ dry-run (ว่าง = โฟลเดอร์เดียวกับโปรแกรม) |
| `log_Level`, `Log_Console`, `log_Backup`, `Log_Size` | การตั้งค่า log |

> ค่า secret (เช่น `DB_PASSWORD`) จะถูกเข้ารหัสในไฟล์ config โดย `LogLibrary`
> กุญแจถูกเก็บที่ `Promotion-ETC-Procese.key` ข้างโปรแกรม หรือผ่าน env `LOGLIB_KEY`

---

## การรัน (Run)

### รันปกติ (loop ต่อเนื่อง)
```bash
python Promotion-ETC-Procese.py
```

### Dry-run (ตรวจสอบก่อนทำจริง — ไม่แตะ DB)
รันรอบเดียว แล้ว export ผลลัพธ์เป็น CSV 2 ไฟล์ แทนการ INSERT/UPDATE:

```bash
python Promotion-ETC-Procese.py --dry-run
```
หรือตั้ง `"Dry_Run": true` ใน config แล้วรันปกติ

ไฟล์ที่ได้ (วางใน `Dry_Run_Path`):

| ไฟล์ | เนื้อหา |
|------|---------|
| `dry_run_insert_<timestamp>.csv` | รายการที่ **จะถูก insert** ลง `PROMOTION_TOLL` |
| `dry_run_update_<timestamp>.csv` | รายการที่ **จะถูก mark** `DMTPX_PROMOTION_DATE` |

> CSV เขียนด้วย `utf-8-sig` เปิดใน Excel แล้วภาษาไทยไม่เพี้ยน

---

## การ Build เป็น Executable (PyInstaller `--onefile`)

### Linux / macOS
```bash
./build.sh
```

### Windows
```bat
build.bat
```

ผลลัพธ์:
- Linux/macOS → `dist/Promotion-ETC-Procese`
- Windows → `dist\Promotion-ETC-Procese.exe`

หลัง build ให้วาง `Promotion-ETC-Procese_config.json` (และ `Promotion-ETC-Procese.key` ถ้าใช้)
ไว้ข้าง executable ก่อนรัน

---

## โครงสร้างไฟล์

```
Promotion-ETC-Procese/
├── Promotion-ETC-Procese.py     # โปรแกรมหลัก
├── LogLibrary.py                # config + logging + การเข้ารหัส
├── requirements.txt             # dependencies
├── build.sh                     # build executable (Linux/macOS)
├── build.bat                    # build executable (Windows)
├── README.md
└── CHANGELOG.md                 # บันทึกการเปลี่ยนแปลง
```

ดูรายละเอียดการเปลี่ยนแปลงได้ที่ [CHANGELOG.md](CHANGELOG.md)
