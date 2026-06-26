# Changelog

บันทึกการเปลี่ยนแปลงของ Promotion-ETC-Procese

## [1.0.2] - 2026-06-26

### Security
- ไม่ log ค่า secret อีกต่อไป: เพิ่ม helper `_redacted()` ปิดบัง `DB_PASSWORD` /
  `PASSWORD` / `PWD` เป็น `***` ในทุกบรรทัดที่ log config

### Fixed
- **SQL syntax `Start_Date`:** ครอบ quote ให้ค่าวันที่ที่แทรกจาก config
  (เดิม `> 2026-06-26 00:00:00.000` ไม่มี quote → `Incorrect syntax near '00'`)
- **Dry-run CSV หายตอนเป็น exe:** เพิ่ม `_get_app_dir()` ใช้ `dirname(sys.executable)`
  เมื่อรันแบบ frozen (PyInstaller `--onefile`) แทนโฟลเดอร์ temp `_MEIxxxx` ที่ถูกลบหลังจบ

## [Unreleased]

### Changed — เปลี่ยนวิธี map เป็น PAN
- เปลี่ยนการจับคู่ระหว่าง Toll Transaction กับ Promotion Register จากเดิม `(ทะเบียน, จังหวัด)`
  มาเป็นการ map ด้วย **PAN** (`PAN_NO`) แบบ normalize (strip + lower)
- แยก logic การจับคู่ออกเป็นฟังก์ชันกลาง `match_transactions_by_pan()` ให้ `main()`
  และ `dry_run()` ใช้ร่วมกัน

### Added — Dry-run
- เพิ่มโหมด `dry_run()` รันรอบเดียว ไม่เขียน DB แต่ export ผลลัพธ์เป็น CSV 2 ไฟล์
  (`dry_run_insert_*.csv`, `dry_run_update_*.csv`) เพื่อตรวจสอบก่อนทำจริง
- เปิดใช้ได้ผ่าน flag `--dry-run` หรือ config `Dry_Run` / `Dry_Run_Path`
- CSV เขียนด้วย `utf-8-sig` รองรับภาษาไทยใน Excel

### Fixed — Bug fixes
- **Alias ไม่ตรงกัน:** แก้ชื่อคอลัมน์ที่ `SELECT` ดึงมา ให้ตรงกับ attribute ที่ใช้ใน
  `insert_Toll_Transactions` / `update_Toll_Transactions` (เดิมเรียก `transaction.ID`,
  `DMTPX_TRX_DATETIME` ฯลฯ ที่ไม่มีจริง → AttributeError)
- **เพิ่ม `DMTPX_ID`** ใน SELECT ของ `get_Toll_Transactions` (จำเป็นสำหรับขั้น update)
- **ป้องกันข้อมูลหาย (Bug A):** เปลี่ยน `insert_Toll_Transactions` เป็น commit ทีละแถว
  และคืน `failed_trans_nos`; แถวที่ insert ล้มเหลว (ไม่ใช่ซ้ำ PK) จะไม่ถูก mark
  เพื่อให้ดึงมา retry รอบถัดไป ส่วนแถวที่ซ้ำ PK ถือว่าสำเร็จและยัง mark ได้
- **Qualify ชื่อตาราง (Bug B):** `SQL_Check` ใช้ `LineOADB.dbo.PROMOTION_TOLL`
  ให้ตรงกับ `SQL_Insert`
- **กันปัดเศษ datetime (Bug C):** `update` ใช้ `DMTPX_TRX_DATETIME BETWEEN DATEADD(SECOND,-1,?)
  AND DATEADD(SECOND,1,?)` แทนการเทียบเท่ากันตรง ๆ

### Build
- เพิ่ม `requirements.txt`, `build.sh`, `build.bat` (build executable ด้วย
  PyInstaller `--onefile`)
