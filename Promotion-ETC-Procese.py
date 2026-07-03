from LogLibrary import Load_Config, Loguru_Logging
import pyodbc
import time
import json
import os
import sys
import csv
from datetime import datetime

# ----------------------- Configuration Values -----------------------
Program_Name = "Promotion-ETC-Procese"
Program_Version = "1.1.0"
# ---------------------------------------------------------------------

# Default configuration for database connections and logging
default_config = {
    "Toll_DB":{
        "DB_SERVER": "",
        "DB_DATABASE": "",
        "DB_USERNAME": "",
        "DB_PASSWORD": "",
        "ODBC_Driver": "ODBC Driver 17 for SQL Server",
        "QUERY_LIMIT": 100,
        "Back_date": 7,
        "Start_Date": "2026-06-26 00:00:00.000",
        "DEADLOCK_RETRY": 3,          # Extra attempts on a SQL Server deadlock (error 1205).
        "DEADLOCK_RETRY_DELAY": 1     # Seconds to wait between deadlock retries.
    },
    "Promotion_DB":{
        "DB_SERVER": "",
        "DB_DATABASE": "",
        "DB_USERNAME": "",
        "DB_PASSWORD": "",
        "ODBC_Driver": "ODBC Driver 17 for SQL Server",
        "DEADLOCK_RETRY": 3,          # Extra attempts on a SQL Server deadlock (error 1205).
        "DEADLOCK_RETRY_DELAY": 1     # Seconds to wait between deadlock retries.
    },
    "RETRY_INTERVAL": 10,  # seconds
    "Dry_Run": False,         # True = run one cycle and export CSV instead of writing to DB.
    "Dry_Run_Path": "",       # Output folder for dry-run CSV files (empty = script directory).
    "log_Level": "DEBUG",
    "Log_Console": 1,         # Set to "true" to enable console logging.
    "log_Backup": 90,         # Log retention duration (number of backup files).
    "Log_Size": "10 MB"       # Maximum log file size before rotation.
}

config = Load_Config(default_config, Program_Name)
logger = Loguru_Logging(config, Program_Name, Program_Version)

# Keys whose values must never be written to the log.
_SECRET_KEYS = {"DB_PASSWORD", "PASSWORD", "PWD"}

def _redacted(value):
    """Return a copy of a config dict with secret values masked for logging."""
    if not isinstance(value, dict):
        return value
    masked = {}
    for k, v in value.items():
        if isinstance(v, dict):
            masked[k] = _redacted(v)
        elif k in _SECRET_KEYS and v:
            masked[k] = "***"
        else:
            masked[k] = v
    return masked

def is_duplicate_key_error(exc):
    """Return True if a pyodbc exception is a SQL Server duplicate-key violation.

    SQL Server raises error 2627 (PRIMARY KEY / UNIQUE constraint) or 2601
    (unique index) with SQLSTATE 23000 on a duplicate insert. A duplicate means
    the row already exists, so it is treated as already processed (mark it and
    move on) rather than a failure to retry forever.
    """
    text = str(exc).lower()
    if "2627" in text or "2601" in text or "duplicate key" in text:
        return True
    # pyodbc stores the SQLSTATE and driver message in exc.args.
    for arg in getattr(exc, "args", ()):
        s = str(arg).lower()
        if "2627" in s or "2601" in s or "duplicate key" in s:
            return True
    return False

def is_deadlock_error(exc):
    """Return True if a pyodbc exception is a SQL Server deadlock victim (error 1205).

    A deadlock is transient: the server picked this session as the victim and
    rolled its transaction back. Retrying the same statement usually succeeds.
    """
    text = str(exc).lower()
    if "1205" in text or "deadlock" in text:
        return True
    for arg in getattr(exc, "args", ()):
        s = str(arg).lower()
        if "1205" in s or "deadlock" in s:
            return True
    return False

def _set_deadlock_priority_low(cursor):
    """Make this session the preferred deadlock victim.

    This is a background/ETL job: when it deadlocks with online (OLTP) traffic it
    should yield rather than abort a user transaction. Paired with the per-row
    deadlock-retry loops, the job simply retries after being chosen as victim,
    which greatly reduces the chance of a deadlock surfacing as a hard failure.
    """
    try:
        cursor.execute("SET DEADLOCK_PRIORITY LOW;")
    except Exception as e:
        logger.debug(f"Could not set DEADLOCK_PRIORITY LOW: {e}")

def get_Tolldb_connection(config):
    """
    Create and return a database connection object for the Toll database.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    try:
        conn_str = (
            f"DRIVER={config.get('ODBC_Driver', 'ODBC Driver 17 for SQL Server')};"
            f"SERVER={config.get('DB_SERVER')};"
            f"DATABASE={config.get('DB_DATABASE')};"
            f"UID={config.get('DB_USERNAME')};"
            f"PWD={config.get('DB_PASSWORD')};"
            "TrustServerCertificate=yes;"
        )
        # Avoid logging the full connection string: it contains the DB password.
        logger.debug("Connecting to Toll database "
                     f"{config.get('DB_SERVER')}/{config.get('DB_DATABASE')}")
        conn = pyodbc.connect(conn_str)
        logger.info("Database connection established successfully!")
        return conn
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        return None

def get_Promotiondb_connection(config):
    """
    Create and return a database connection object for the Promotion database.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    try:
        conn_str = (
            f"DRIVER={config.get('ODBC_Driver', 'ODBC Driver 17 for SQL Server')};"
            f"SERVER={config.get('DB_SERVER')};"
            f"DATABASE={config.get('DB_DATABASE')};"
            f"UID={config.get('DB_USERNAME')};"
            f"PWD={config.get('DB_PASSWORD')};"
            "TrustServerCertificate=yes;"
        )
        # Avoid logging the full connection string: it contains the DB password.
        logger.debug("Connecting to Promotion database "
                     f"{config.get('DB_SERVER')}/{config.get('DB_DATABASE')}")
        conn = pyodbc.connect(conn_str)
        logger.info("Promotion database connection established successfully!")
        return conn
    except Exception as e:
        logger.error(f"Failed to connect to Promotion database: {e}")
        return None
       
def get_Toll_Transactions(config):
    """
    Fetch transactions from the Toll database.
    Returns a list of transaction rows.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    try:
        logger.info("Fetching transactions from the Toll database...")
        conn = get_Tolldb_connection(config)
        if not conn:
            logger.error("No connection to Toll database. Returning empty list.")
            return []

        cursor = conn.cursor()
        _set_deadlock_priority_low(cursor)
        SQL_Select = f"""
            SELECT top {config.get('QUERY_LIMIT', 100)}
            dpt.DMTPX_ID as DMTPX_ID
            ,CONCAT(FORMAT(dpt.DMTPX_TRX_DATETIME, 'yyyyMMddHHmmss'),'_',dpt.DMTPX_PAN ,'_',dpt.DMTPX_PLAZA_ID) as TRANS_NO
            ,dpt.DMTPX_TRX_DATETIME as TRX_DATETIME
            ,dpt.DMTPX_TSB_ID  as TSB_ID
            ,dpt.DMTPX_PLAZA_ID as PLAZA_ID
            ,dpt.DMTPX_LANE_ID as LANE_ID
            ,dpt.DMTPX_PRICE_IN_CURRENCY  as PRICE
            ,dpt.DMTPX_PAN as PAN_NO
            ,null as SEND_DATETIME
            ,'41320' as CREATE_BY
            ,GETDATE() as CREATE_DATETIME
            ,'41320' as UPDATE_BY
            ,GETDATE() as UPDATE_DATETIME
            FROM DMT_PASSING_TRANSACTION dpt
            WHERE dpt.DMTPX_TRX_DATETIME BETWEEN DATEADD(DAY,-{config.get('Back_date',7)},CONCAT(CONVERT(DATE,GETDATE()),' 00:00:00.000'))
                        AND DATEADD(minute,-1,GETDATE())
            and dpt.DMTPX_TRX_DATETIME > '{config.get('Start_Date','2026-06-26 00:00:00.000')}'
            and dpt.DMTPX_PROMOTION_DATE is null
            and dpt.DMTPX_TC_PAYMENTMETHOD_ID in (5,6)
            and dpt.DMTPX_SIGNAL_CODE in (2,10,19,82)
        """
        cursor.execute(SQL_Select)
        transactions = cursor.fetchall()
        logger.info(f"Fetched {len(transactions)} transactions from the Toll database.")
        cursor.close()
        conn.close()
        return transactions

    except Exception as e:
        logger.error(f"Error fetching transactions: {e}")
        return []
    
def get_Promotion_Register(config):
    """
    Fetch promotion register from the Promotion database.
    Returns a list of promotion rows.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    try:
        logger.info("Fetching promotion register from the Promotion database...")
        conn = get_Promotiondb_connection(config)
        if not conn:
            logger.error("No connection to Promotion database. Returning empty list.")
            return []

        cursor = conn.cursor()
        SQL_Select = """
            SELECT pr.PAN_NO
            FROM LineOADB.dbo.PROMOTION_REGISTER pr
            WHERE pr.CARD_STATUS = 'A'
        """
        cursor.execute(SQL_Select)
        promotions = cursor.fetchall()
        logger.info(f"Fetched {len(promotions)} promotions from the Promotion database.")
        cursor.close()
        conn.close()
        return promotions

    except Exception as e:
        logger.error(f"Error fetching promotions: {e}")
        return []
    
def insert_Toll_Transactions(config, transactions):
    """
    Insert matched transactions into the Promotion Toll database (per-row commit).

    Behaviour:
    - If a transaction already exists (by TRANS_NO) it is treated as processed:
      the insert is skipped but the row stays eligible to be marked in the Toll DB.
    - If an insert fails for any other reason, that single row is rolled back and
      its TRANS_NO is added to the returned set so the caller will NOT mark it
      (it will be retried on the next run). Other rows are unaffected.

    Returns a set of TRANS_NO that failed to insert and must not be marked.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")

    SQL_Insert = """
    INSERT INTO LineOADB.dbo.PROMOTION_TOLL
    (TRANS_NO, TRX_DATETIME, TSB_ID, PLAZA_ID, LANE_ID, PRICE, PAN_NO, SEND_DATETIME, CREATE_BY, CREATE_DATETIME, UPDATE_BY, UPDATE_DATETIME)
    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
    """
    SQL_Check = "SELECT COUNT(1) FROM LineOADB.dbo.PROMOTION_TOLL WHERE TRANS_NO = ?"

    failed_trans_nos = set()
    conn = None
    try:
        conn = get_Promotiondb_connection(config)
        if not conn:
            logger.error("No connection to Promotion database. Insert aborted.")
            # Nothing was inserted: do not mark any matched row as processed.
            return {getattr(t, "TRANS_NO", None) for t in transactions}

        cursor = conn.cursor()
        _set_deadlock_priority_low(cursor)
        deadlock_retry = config.get('DEADLOCK_RETRY', 3)
        retry_delay = config.get('DEADLOCK_RETRY_DELAY', 1)
        inserted_count = 0
        existed_count = 0
        duplicate_count = 0
        failed_count = 0
        total = len(transactions)
        for index, transaction in enumerate(transactions, start=1):
            trans_no = getattr(transaction, "TRANS_NO", None)
            attempt = 0
            while True:
                attempt += 1
                try:
                    cursor.execute(SQL_Check, transaction.TRANS_NO)
                    exists = cursor.fetchone()[0]
                    if exists:
                        existed_count += 1
                        logger.info(f"[{index}/{total}] Transaction {trans_no} already exists. Skipping insert.")
                        break
                    cursor.execute(
                        SQL_Insert,
                        transaction.TRANS_NO,
                        transaction.TRX_DATETIME,
                        transaction.TSB_ID,
                        transaction.PLAZA_ID,
                        transaction.LANE_ID,
                        transaction.PRICE,
                        transaction.PAN_NO,
                        transaction.SEND_DATETIME,
                        transaction.CREATE_BY,
                        transaction.CREATE_DATETIME,
                        transaction.UPDATE_BY,
                        transaction.UPDATE_DATETIME,
                    )
                    conn.commit()
                    inserted_count += 1
                    logger.debug(f"[{index}/{total}] Inserted transaction {trans_no} into Promotion Toll database.")
                    break
                except Exception as e:
                    conn.rollback()
                    # Duplicate key (row inserted concurrently / pre-check race): the
                    # row already exists, so treat it as processed. It must be marked
                    # in the Toll DB and NOT retried forever.
                    if is_duplicate_key_error(e):
                        duplicate_count += 1
                        logger.info(f"[{index}/{total}] Transaction {trans_no} duplicate key; treated as already processed.")
                        break
                    # Deadlock victim (error 1205): transient. Retry the same row a
                    # few times before giving up.
                    if is_deadlock_error(e) and attempt <= deadlock_retry:
                        logger.warning(
                            f"[{index}/{total}] Deadlock inserting {trans_no} "
                            f"(attempt {attempt}/{deadlock_retry}); retrying in {retry_delay}s."
                        )
                        time.sleep(retry_delay)
                        continue
                    # Any other failure (or deadlock retries exhausted): flag this
                    # row so the caller skips its Toll-DB update. It stays unmarked
                    # and is retried on the next run. NEVER mark a failed row.
                    failed_count += 1
                    logger.error(f"[{index}/{total}] Error inserting transaction {trans_no}: {e}")
                    failed_trans_nos.add(trans_no)
                    break
        logger.info(
            f"Insert summary: inserted={inserted_count}, already_existed={existed_count}, "
            f"duplicate_key={duplicate_count}, failed={failed_count} (total={total})."
        )

    except Exception as e:
        logger.error(f"Error inserting transactions: {e}")
        if conn:
            conn.rollback()
        # Unknown failure: be safe and mark every matched row as failed.
        failed_trans_nos.update(getattr(t, "TRANS_NO", None) for t in transactions)
    finally:
        if conn:
            conn.close()

    return failed_trans_nos

def update_Toll_Transactions(config, transactions):
    """
    Update specific transactions in the Toll database to set DMTPX_PROMOTION_DATE.
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    conn = None
    try:
        conn = get_Tolldb_connection(config)
        if not conn:
            logger.error("No connection to Toll database. Update aborted.")
            return

        cursor = conn.cursor()
        _set_deadlock_priority_low(cursor)
        deadlock_retry = config.get('DEADLOCK_RETRY', 3)
        retry_delay = config.get('DEADLOCK_RETRY_DELAY', 1)
        SQL_Update = """
            UPDATE DMT_PASSING_TRANSACTION
            SET DMTPX_PROMOTION_DATE = getdate()
            WHERE DMTPX_ID = ?
            and DMTPX_TRX_DATETIME BETWEEN DATEADD(SECOND, -1, ?) AND DATEADD(SECOND, 1, ?)
        """
        updated_count = 0
        no_match_count = 0
        failed_count = 0
        total = len(transactions)
        for index, transaction in enumerate(transactions, start=1):
            dmtpx_id = getattr(transaction, "DMTPX_ID", None)
            trx_dt = getattr(transaction, "TRX_DATETIME", None)
            attempt = 0
            while True:
                attempt += 1
                try:
                    cursor.execute(SQL_Update, transaction.DMTPX_ID, transaction.TRX_DATETIME, transaction.TRX_DATETIME)
                    # rowcount == 0 means the DMTPX_ID + datetime window matched no
                    # row, so the promotion date was NOT set: warn instead of
                    # failing silently.
                    if cursor.rowcount == 0:
                        conn.commit()
                        no_match_count += 1
                        logger.warning(
                            f"[{index}/{total}] Update affected 0 rows "
                            f"(DMTPX_ID={dmtpx_id}, TRX_DATETIME={trx_dt}); not marked."
                        )
                        break
                    conn.commit()
                    updated_count += 1
                    logger.debug(f"[{index}/{total}] Updated DMTPX_ID={dmtpx_id} (TRX_DATETIME={trx_dt}).")
                    break
                except Exception as e:
                    # Roll back just this row so one failure does not poison the batch.
                    conn.rollback()
                    # Deadlock victim (error 1205): transient. Retry the same row a
                    # few times before giving up.
                    if is_deadlock_error(e) and attempt <= deadlock_retry:
                        logger.warning(
                            f"[{index}/{total}] Deadlock updating DMTPX_ID={dmtpx_id} "
                            f"(attempt {attempt}/{deadlock_retry}); retrying in {retry_delay}s."
                        )
                        time.sleep(retry_delay)
                        continue
                    failed_count += 1
                    logger.error(f"[{index}/{total}] Error updating DMTPX_ID={dmtpx_id}: {e}")
                    break
        logger.info(
            f"Update summary: updated={updated_count}, no_match={no_match_count}, "
            f"failed={failed_count} (total={total})."
        )

    except Exception as e:
        logger.error(f"Error updating transaction: {e}")
        if conn:
            conn.rollback()
    finally:
        if conn:
            conn.close()

def normalize_text(value):
    """Return a safe normalized string: strip + lower, handling None."""
    if value is None:
        return ""
    try:
        return str(value).strip().lower()
    except Exception:
        return ""

def match_transactions_by_pan(transactions, promotions):
    """
    Match toll transactions against the promotion register by PAN.
    Returns the list of transactions whose PAN is registered for the promotion.
    """
    # Build a lookup set of PAN_NO once so matching is
    # O(transactions) instead of O(transactions x promotions).
    promotion_keys = {
        normalize_text(getattr(promotion, "PAN_NO", None))
        for promotion in promotions
    }
    promotion_keys.discard("")
    logger.info(
        f"Matching {len(transactions)} transactions against {len(promotions)} promotions "
        f"({len(promotion_keys)} unique PAN keys)."
    )

    matched_transactions = []
    for transaction in transactions:
        pan = normalize_text(getattr(transaction, "PAN_NO", None))
        if pan and pan in promotion_keys:
            logger.debug(
                f"Promotion found for PAN {transaction.PAN_NO} in transaction {transaction.DMTPX_ID}."
            )
            matched_transactions.append(transaction)
    logger.info(f"Matched {len(matched_transactions)} transactions by PAN.")
    return matched_transactions

def main(config):
    """
    Main function to process transactions:
    - Fetch transactions and promotions
    - Match and insert promotions
    - Update matched transactions in Toll DB
    """
    logger.debug(f"Using configuration: {_redacted(config)}")
    try:
        # Fetch transactions from Toll DB
        transactions = get_Toll_Transactions(config.get('Toll_DB'))
        #logger.info(f"Fetched {len(transactions)} transactions from the Toll database.")
        logger.debug(f"Transactions: {transactions}")

        # Fetch promotions from Promotion DB
        promotions = get_Promotion_Register(config.get('Promotion_DB'))
        #logger.info(f"Fetched {len(promotions)} promotions from the Promotion database.")
        logger.debug(f"Promotions: {promotions}")

        # Match transactions with promotions by PAN
        matched_transactions = match_transactions_by_pan(transactions, promotions)

        # Insert matched transactions into Promotion Toll DB.
        # failed_trans_nos = matched rows whose insert failed (non-duplicate) and
        # must NOT be marked, so they are retried on the next run.
        failed_trans_nos = set()
        if matched_transactions:
            logger.info(f"Inserting {len(matched_transactions)} matched transactions into the Promotion Toll database.")
            failed_trans_nos = insert_Toll_Transactions(config.get('Promotion_DB'), matched_transactions)
        else:
            logger.info("No matched transactions to insert into the Promotion Toll database.")

        # Update the original transactions in the Toll database, except matched
        # rows whose insert failed (they stay unmarked for the next retry).
        if transactions:
            to_update = [t for t in transactions if getattr(t, "TRANS_NO", None) not in failed_trans_nos]
            skipped = len(transactions) - len(to_update)
            if skipped:
                logger.warning(f"Skipping promotion-date update for {skipped} transactions whose insert failed; will retry next run.")
            if to_update:
                logger.info(f"Updating {len(to_update)} transactions in the Toll database.")
                update_Toll_Transactions(config.get('Toll_DB'), to_update)

        logger.info("All transactions processed successfully.")
    except Exception as e:
        logger.error(f"Error processing transactions in main: {e}")
        return

def _get_app_dir():
    """
    Return the directory the program runs from.
    When packaged with PyInstaller (--onefile) __file__ points to a temporary
    _MEIxxxx folder that is deleted on exit, so use the executable's folder.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def _write_rows_to_csv(file_path, rows, columns):
    """Write pyodbc rows to a CSV file using the given column (attribute) names."""
    # utf-8-sig so Thai text opens correctly in Excel.
    with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([getattr(row, col, None) for col in columns])

def dry_run(config):
    """
    Dry-run mode: run a SINGLE cycle without touching the databases.

    Instead of INSERT/UPDATE, export what WOULD happen to CSV files for review:
    - dry_run_insert_<timestamp>.csv : matched rows that would be inserted into
      LineOADB.dbo.PROMOTION_TOLL.
    - dry_run_update_<timestamp>.csv : rows that would be marked with
      DMTPX_PROMOTION_DATE in DMT_PASSING_TRANSACTION.

    No INSERT and no UPDATE are performed.
    """
    logger.info("=== DRY-RUN MODE: no data will be written to any database ===")
    try:
        # Read-only fetches (safe).
        transactions = get_Toll_Transactions(config.get('Toll_DB'))
        promotions = get_Promotion_Register(config.get('Promotion_DB'))

        # Same matching logic as the real run.
        matched_transactions = match_transactions_by_pan(transactions, promotions)
        logger.info(
            f"Dry-run: fetched {len(transactions)} transactions, "
            f"matched {len(matched_transactions)} by PAN."
        )

        # Resolve output folder (configurable, defaults to the script directory).
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = config.get('Dry_Run_Path') or _get_app_dir()
        os.makedirs(out_dir, exist_ok=True)

        insert_csv = os.path.join(out_dir, f"dry_run_insert_{timestamp}.csv")
        update_csv = os.path.join(out_dir, f"dry_run_update_{timestamp}.csv")

        # Columns mirror the real INSERT statement.
        insert_columns = [
            "TRANS_NO", "TRX_DATETIME", "TSB_ID", "PLAZA_ID", "LANE_ID", "PRICE",
            "PAN_NO", "SEND_DATETIME", "CREATE_BY", "CREATE_DATETIME",
            "UPDATE_BY", "UPDATE_DATETIME",
        ]
        # Columns identifying rows that would be marked in the Toll DB.
        update_columns = ["DMTPX_ID", "TRANS_NO", "TRX_DATETIME", "PAN_NO"]

        _write_rows_to_csv(insert_csv, matched_transactions, insert_columns)
        logger.info(
            f"Dry-run: {len(matched_transactions)} rows WOULD be inserted -> {insert_csv}"
        )

        # In a real run every fetched row is marked unless its insert failed;
        # in dry-run nothing fails, so all fetched rows would be marked.
        _write_rows_to_csv(update_csv, transactions, update_columns)
        logger.info(
            f"Dry-run: {len(transactions)} rows WOULD be marked with DMTPX_PROMOTION_DATE -> {update_csv}"
        )

        logger.info("Dry-run complete. No database changes were made.")
    except Exception as e:
        logger.error(f"Error during dry-run: {e}")

if __name__ == "__main__":

    # Dry-run: validate one cycle and export CSV instead of writing to the DB.
    # Trigger with `python Promotion-ETC-Procese.py --dry-run` or set
    # config["Dry_Run"] = True.
    if "--dry-run" in sys.argv or config.get("Dry_Run"):
        dry_run(config)
        sys.exit(0)

    while True:
        try:
            main(config)
            retry_interval = config.get('RETRY_INTERVAL', 10)
            logger.info(f"Run complete. Waiting for {retry_interval} seconds before the next run.")
            time.sleep(retry_interval)
        except KeyboardInterrupt:
            logger.info("Processing interrupted by user. Shutting down.")
            break
        except Exception as e:
            logger.critical(f"An unhandled exception occurred in the main loop: {e}", exc_info=True)
            time.sleep(60)