import sqlite3
from datetime import datetime
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel
from typing import Optional,Literal
import logging
import os
from fastapi.responses import FileResponse
from databases import main

# ═══════════════════════════════════════════════════════════
#  Logging Config
# ═══════════════════════════════════════════════════════════
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",)
logger = logging.getLogger("GHG Emissions API")

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Server startup")
    try:
        main()
        logger.info("Database initialized")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise

    yield
    logger.info("Server shutdown")
    
 
app = FastAPI(title="GHG Emissions API", version="1.0.0", lifespan=lifespan)
 
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
 
DATABASE = "GHG.db"
 
# ─────────────────────────────────────────────
# DB HELPER
# ─────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row      # lets us do row["column_name"]
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn
 
 
# ─────────────────────────────────────────────
# REQUEST BODY MODELS
# ─────────────────────────────────────────────
class Scope1Input(BaseModel):
    section: str                  # e.g. "Pellet Plant"
    material: str                 # e.g. "Diesel"
    unit: Literal["tonnes", "KL", "kNm3", "Nm3"]                  # e.g. "KL"
    quantity: float               # e.g. 500.0
    activity_date: str            # e.g. "2024-03-15"
    quarter: Optional[str] = None # e.g. "Q1" (auto-detected if not given)
 
class Scope2Input(BaseModel):
    section: str                  # e.g. "EAF"
    material: str                 # e.g. "Purchased Electricity - Grid - State Utility"
    unit: Literal["kWh", "GJ"]                    # e.g. "kWh"
    quantity: float               # e.g. 60000.0
    activity_date: str            # e.g. "2024-04-10"
    quarter: Optional[str] = None
 
class OverrideInput(BaseModel):
    new_value: float              # corrected emission value
    reason: str                   # why it was changed
    changed_by: str               # who made the change
 
class MetricInput(BaseModel):
    metric_date: str              # e.g. "2024-06-30"
    metric_name: str              # e.g. "Steel Produced"
    value: float                  # e.g. 48000
    unit: Literal["tonnes", "kWh", "persons", "GJ", "KL"]                     # e.g. "tonnes"
 
 
# ─────────────────────────────────────────────
# HELPER: auto-detect quarter from date
# ─────────────────────────────────────────────
def date_to_quarter(date_str: str) -> str:
    month = int(date_str[5:7])
    if month <= 3:  return "Q1"
    if month <= 6:  return "Q2"
    if month <= 9:  return "Q3"
    return "Q4"
 
 
# ─────────────────────────────────────────────
# HELPER: get emission factor valid on a date
# (historical accuracy — core requirement!)
# ─────────────────────────────────────────────
def get_valid_factor(conn, material: str, scope: str, activity_date: str):
    """
    Returns the emission factor that was valid ON the activity_date.
    This is what makes historical accuracy work — old records use old factors.
    """
    row = conn.execute("""
        SELECT id, co2e_value
        FROM EmissionFactors
        WHERE activity_name = ?
          AND scope         = ?
          AND valid_from   <= ?
          AND valid_to     >= ?
        ORDER BY valid_from DESC
        LIMIT 1
    """, (material, scope, activity_date, activity_date)).fetchone()
    return row

# ── ROOT: health check ─────────────────────────────────
@app.get("/")
def root():
    return {"status": "GHG Platform API is running"}
 
# ═══════════════════════════════════════════════════════
#  CORE CRUD APIs
# ═══════════════════════════════════════════════════════
 
# ── API 1: POST /emissions/scope1 ──────────────────────
@app.post("/emissions/scope1")
def add_scope1(data: Scope1Input):
    """
    Creates a new Scope 1 emission record.
    Automatically finds the correct emission factor for the activity date
    and calculates GHG emissions.
    """
    conn = get_db()
 
    quarter = data.quarter or date_to_quarter(data.activity_date)
 
    # Step 1: Find valid emission factor for this material on this date
    factor = get_valid_factor(conn, data.material, "Scope 1", data.activity_date)
    if not factor:
        raise HTTPException(
            status_code=404,
            detail=f"No emission factor found for '{data.material}' on {data.activity_date}"
        )
 
    # Step 2: Calculate GHG = quantity × emission factor
    ghg_emission = round(data.quantity * factor["co2e_value"], 4)
 
    # Step 3: Insert record
    cursor = conn.execute("""
        INSERT INTO EmissionRecords
            (factor_id, scope, section, material, unit, quantity, ghg_emission, quarter, activity_date)
        VALUES (?, 'Scope 1', ?, ?, ?, ?, ?, ?, ?)
    """, (factor["id"], data.section, data.material, data.unit,
          data.quantity, ghg_emission, quarter, data.activity_date))
 
    conn.commit()
    record_id = cursor.lastrowid
    conn.close()
 
    return {
        "message"    : "Scope 1 record created successfully",
        "record_id"  : record_id,
        "material"   : data.material,
        "quantity"   : data.quantity,
        "ef_used"    : factor["co2e_value"],
        "ghg_emission": ghg_emission,
        "quarter"    : quarter,
    }
 
 
# ── API 2: POST /emissions/scope2 ──────────────────────
@app.post("/emissions/scope2")
def add_scope2(data: Scope2Input):
    """
    Creates a new Scope 2 (electricity/energy) emission record.
    Uses the emission factor valid at the time of activity.
    """
    conn = get_db()
 
    quarter = data.quarter or date_to_quarter(data.activity_date)
 
    factor = get_valid_factor(conn, data.material, "Scope 2", data.activity_date)
    if not factor:
        raise HTTPException(
            status_code=404,
            detail=f"No Scope 2 factor found for '{data.material}' on {data.activity_date}"
        )
 
    ghg_emission = round(data.quantity * factor["co2e_value"], 4)
 
    cursor = conn.execute("""
        INSERT INTO EmissionRecords
            (factor_id, scope, section, material, unit, quantity, ghg_emission, quarter, activity_date)
        VALUES (?, 'Scope 2', ?, ?, ?, ?, ?, ?, ?)
    """, (factor["id"], data.section, data.material, data.unit,
          data.quantity, ghg_emission, quarter, data.activity_date))
 
    conn.commit()
    record_id = cursor.lastrowid
    conn.close()
 
    return {
        "message"    : "Scope 2 record created successfully",
        "record_id"  : record_id,
        "material"   : data.material,
        "quantity"   : data.quantity,
        "ef_used"    : factor["co2e_value"],
        "ghg_emission": ghg_emission,
        "quarter"    : quarter,
    }
 
 
# ── API 3: PUT /emissions/{record_id}/override ─────────
@app.put("/emissions/{record_id}/override")
def override_emission(record_id: int, data: OverrideInput):
    """
    Manually overrides a GHG emission value.
    Saves the old value, new value, reason, and who changed it in AuditLog.
    Sets is_overridden = 1 on the record.
    """
    conn = get_db()
 
    # Step 1: Get current record
    record = conn.execute(
        "SELECT id, ghg_emission FROM EmissionRecords WHERE id = ?", (record_id,)
    ).fetchone()
 
    if not record:
        raise HTTPException(status_code=404, detail=f"Record {record_id} not found")
 
    old_value = record["ghg_emission"]
 
    # Step 2: Log to AuditLog BEFORE changing the value
    conn.execute("""
        INSERT INTO AuditLog (record_id, old_value, new_value, reason, changed_by)
        VALUES (?, ?, ?, ?, ?)
    """, (record_id, old_value, data.new_value, data.reason, data.changed_by))
 
    # Step 3: Update EmissionRecords with new value + mark as overridden
    conn.execute("""
        UPDATE EmissionRecords
        SET ghg_emission   = ?,
            is_overridden  = 1
        WHERE id = ?
    """, (data.new_value, record_id))
 
    conn.commit()
    conn.close()
 
    return {
        "message"    : "Record overridden successfully",
        "record_id"  : record_id,
        "old_value"  : old_value,
        "new_value"  : data.new_value,
        "reason"     : data.reason,
        "changed_by" : data.changed_by,
        "changed_at" : datetime.now().isoformat(),
    }
 
 
# ── API 4: GET /audit-log ──────────────────────────────
@app.get("/audit-log")
def get_audit_log():
    """
    Returns all manual override records — full audit trail.
    """
    conn = get_db()
    rows = conn.execute("""
        SELECT
            a.id,
            a.record_id,
            r.material,
            r.scope,
            a.old_value,
            a.new_value,
            a.reason,
            a.changed_by,
            a.changed_at
        FROM AuditLog a
        JOIN EmissionRecords r ON a.record_id = r.id
        ORDER BY a.changed_at DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ═══════════════════════════════════════════════════════
# ANALYTICS APIs
# ═══════════════════════════════════════════════════════
 
# ── API 5: GET /analytics/yoy ──────────────────────────
@app.get("/analytics/yoy")
def yoy_emissions():
    """
    Returns total GHG emissions grouped by Year + Scope.
    Powers the Stacked Bar Chart on the dashboard.
    
    """
    conn = get_db()
    rows = conn.execute("""
        SELECT
            CAST(strftime('%Y', activity_date) AS INTEGER) AS year,
            scope,
            ROUND(SUM(ghg_emission), 2)                   AS total_emissions
        FROM EmissionRecords
        WHERE scope IN ('Scope 1', 'Scope 2')
        GROUP BY year, scope
        ORDER BY year, scope
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]
 
 
# ── API 6: GET /analytics/intensity ───────────────────
@app.get("/analytics/intensity")
def emission_intensity(quarter: Optional[str] = None):
    """
    Calculates: total GHG emissions / steel produced = kgCO₂e per tonne of steel
    
    Optional filter: ?quarter=Q1
    Powers the KPI Card / Gauge Chart on the dashboard.
   
    """
    conn = get_db()
 
    # Build filter clause
    where = "WHERE scope IN ('Scope 1', 'Scope 2')"
    params_emissions = []
    params_metrics   = []
 
    if quarter:
        where += " AND quarter = ?"
        params_emissions.append(quarter)
 
    # Total emissions for the period
    em_row = conn.execute(f"""
        SELECT ROUND(SUM(ghg_emission), 2) AS total
        FROM EmissionRecords {where}
    """, params_emissions).fetchone()
 
    # Steel produced for the period
    metric_where = "WHERE metric_name = 'Steel Produced'"
    if quarter:
        # Map Q1→Q1 date pattern
        qmap = {"Q1":"03-31","Q2":"06-30","Q3":"09-30","Q4":"12-31"}
        if quarter in qmap:
            metric_where += f" AND metric_date LIKE '%-{qmap[quarter]}'"
 
    steel_row = conn.execute(f"""
        SELECT SUM(value) AS total FROM BusinessMetrics {metric_where}
    """).fetchone()
 
    conn.close()
 
    total_emissions  = em_row["total"]    or 0
    steel_produced   = steel_row["total"] or 1   # avoid division by zero
 
    # Convert tCO2 → kgCO2 (×1000), divide by tonnes of steel
    intensity = round((total_emissions * 1000) / steel_produced, 4)
 
    return {
        "quarter"                  : quarter or "Full Year",
        "total_emissions_tCO2"     : total_emissions,
        "steel_produced_tonnes"    : steel_produced,
        "intensity_kgCO2_per_tonne": intensity,
    }
 
 
# ── API 7: GET /analytics/hotspot ─────────────────────
@app.get("/analytics/hotspot")
def emission_hotspot(scope: Optional[str] = None, top_n: int = 10):
    """
    Breaks down total emissions by material/source.
    Returns top N contributors and their percentage share.
    Powers the Donut Chart on the dashboard.
    
    Optional filters: ?scope=Scope 1&top_n=5
    
    """
    conn = get_db()
 
    where  = "WHERE 1=1"
    params = []
    if scope:
        where += " AND scope = ?"
        params.append(scope)
 
    rows = conn.execute(f"""
        SELECT
            material,
            scope,
            ROUND(SUM(ghg_emission), 2)  AS total_emissions
        FROM EmissionRecords
        {where}
        GROUP BY material, scope
        ORDER BY total_emissions DESC
        LIMIT ?
    """, params + [top_n]).fetchall()
 
    # Calculate percentage share of each source
    grand_total = sum(r["total_emissions"] for r in rows) or 1
 
    result = []
    for r in rows:
        result.append({
            "material"        : r["material"],
            "scope"           : r["scope"],
            "total_emissions" : r["total_emissions"],
            "percentage"      : round(r["total_emissions"] / grand_total * 100, 2),
        })
 
    conn.close()
    return result
 
 
# ── API 8: GET /analytics/trend ───────────────────────
@app.get("/analytics/trend")
def monthly_trend(year: int = 2024):
    """
    Returns total GHG emissions grouped by month for a given year.
    Powers the Line Chart on the dashboard.
    
    """
    conn = get_db()
    rows = conn.execute("""
        SELECT
            strftime('%Y-%m', activity_date)    AS month,
            scope,
            ROUND(SUM(ghg_emission), 2)         AS total_emissions
        FROM EmissionRecords
        WHERE strftime('%Y', activity_date) = ?
          AND scope IN ('Scope 1', 'Scope 2', 'Scope 3')
        GROUP BY month, scope
        ORDER BY month, scope
    """, (str(year),)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
 
 
# ═══════════════════════════════════════════════════════
# FRONTEND SUPPORT API
# ═══════════════════════════════════════════════════════
 
# ── API 9: POST /metrics ───────────────────────────────
@app.post("/metrics", summary="Add a business metric (e.g. Steel Produced)")
def add_metric(data: MetricInput):
    """
    Adds a business metric used for emission intensity calculations.
    e.g. Steel Produced, Total Employees, Revenue
    """
    conn = get_db()
 
    cursor = conn.execute("""
        INSERT INTO BusinessMetrics (metric_date, metric_name, value, unit)
        VALUES (?, ?, ?, ?)
    """, (data.metric_date, data.metric_name, data.value, data.unit))
 
    conn.commit()
    metric_id = cursor.lastrowid
    conn.close()
 
    return {
        "message"    : "Business metric saved successfully",
        "metric_id"  : metric_id,
        "metric_name": data.metric_name,
        "value"      : data.value,
        "unit"       : data.unit,
        "metric_date": data.metric_date,
    }

# Get the folder where main.py lives
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
@app.get('/dashboard')
def serve_dashboard():
    html_path = os.path.join(BASE_DIR, "dashboard.html")
    
    # Debug — print exact path being looked up
    print(f"Looking for HTML at: {html_path}")
    print(f"File exists: {os.path.exists(html_path)}")
    
    return FileResponse(html_path,media_type='text/html')