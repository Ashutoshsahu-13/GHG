import sqlite3
import pandas as pd

DATABASE_NAME = 'GHG.db'
EXCEL_FILE_PATH = 'GHG Sheet .xlsx'

QUARTER_DATE = {
    'Q1': '2024-03-31',
    'Q2': '2024-06-30',
    'Q3': '2024-09-30',
    'Q4': '2024-12-31',
}

#------------------
#Database Connection
#------------------
def create_connection():
    conn=sqlite3.connect(DATABASE_NAME)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


#--------------------
# Tabel creation
#--------------------
def create_tables(conn):
    cursor = conn.cursor()
    
    #Drop table if exists
    cursor.execute("DROP TABLE IF EXISTS EmissionFactors;")
    cursor.execute("DROP TABLE IF EXISTS EmissionRecords;")
    cursor.execute("DROP TABLE IF EXISTS AuditLog;")
    cursor.execute("DROP TABLE IF EXISTS BusinessMetrics;")
   
    #EmissionFactors table
    cursor.execute("""
                   
                CREATE TABLE  EmissionFactors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                activity_name TEXT NOT NULL,
                scope TEXT NOT NULL,
                co2e_value REAL NOT NULL,
                unit TEXT NOT NULL,
                source TEXT,
                valid_from DATE NOT NULL,
                valid_to DATE NOT NULL
                );
                """)
    #EmissionRecords table
    cursor.execute("""
                   
                CREATE TABLE  EmissionRecords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                factor_id INTEGER,
                scope TEXT NOT NULL,
                section TEXT,
                material TEXT NOT NULL,
                unit TEXT,
                quantity REAL NOT NULL,
                ghg_emission REAL NOT NULL,
                quarter TEXT,
                activity_date DATE,
                is_overridden INTEGER DEFAULT 0,
                FOREIGN KEY (factor_id) REFERENCES EmissionFactors(id)
                );
                """)
    #AuditLog table
    cursor.execute("""
                
                CREATE TABLE IF NOT EXISTS AuditLog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_id INTEGER,
                old_value REAL,
                new_value REAL,
                reason TEXT,
                changed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                changed_by TEXT,
                FOREIGN KEY (record_id) REFERENCES EmissionRecords(id)
                );
                """)
    #BusinessMetrics table
    cursor.execute("""
                   
                CREATE TABLE IF NOT EXISTS BusinessMetrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                metric_date DATE NOT NULL,
                metric_name TEXT NOT NULL,
                value REAL NOT NULL,
                unit TEXT
                );
                """)
    conn.commit()
# ─────────────────────────────────────────────
#  READ EXCEL — all 3 sheets in one go
# ─────────────────────────────────────────────

def read_file():
     # pandas reads all sheets into a dict of DataFrames
    sheets = pd.read_excel(
        EXCEL_FILE_PATH,
        sheet_name=["Scope 1", "Scope 2", "Scope 3"]
    )
    df1 = sheets["Scope 1"].dropna(subset=["Material"])
    df2 = sheets["Scope 2"].dropna(subset=["Energy Type"])
    df3 = sheets["Scope 3"].dropna(subset=["Scope 3 Category"])
 
    return df1,df2,df3
# ─────────────────────────────────────────────
#  INSERT EmissionFactors
# ─────────────────────────────────────────────
def insert_emission_factors(conn, df1, df2):
 
    # ── Scope 1: unique materials ──
    scope1_factors = (
        df1[["Material", "Emission Factor", "Unit of Emission Factor", "Data Source for Emission Factor"]]
        .drop_duplicates(subset="Material")          # one row per unique material
        .rename(columns={
            "Material"                       : "activity_name",
            "Emission Factor"                : "co2e_value",
            "Unit of Emission Factor"        : "unit",
            "Data Source for Emission Factor": "source",
        })
        .assign(scope="Scope 1", valid_from="2024-01-01", valid_to="2024-12-31")
    )[["activity_name","scope","co2e_value","unit","source","valid_from","valid_to"]]
 
    # ── Scope 2: unique energy type + supplier combos ──
    df2["activity_name"] = df2["Energy Type"] + " - " + df2["Supplier/Source"]
 
    scope2_factors = (
        df2[["activity_name", "Emission Factor (tCO₂/unit)", "Unit", "Grid Emission Factor Source"]]
        .drop_duplicates(subset="activity_name")
        .rename(columns={
            "Emission Factor (tCO₂/unit)" : "co2e_value",
           
            "Grid Emission Factor Source"  : "source",
        })
        .assign(scope="Scope 2", valid_from="2024-01-01", valid_to="2024-12-31", unit= "tCO2/" + df2["Unit"])
    )[["activity_name","scope","co2e_value","unit","source","valid_from","valid_to"]]
 
    # ── Expired historical factors (for historical accuracy feature) ──
    expired = pd.DataFrame([
        ("Grid Electricity", "Scope 2", 0.79, "tCO2/kWh", "CEA India 2022", "2022-01-01", "2022-12-31"),
        ("Grid Electricity", "Scope 2", 0.76, "tCO2/kWh", "CEA India 2021", "2021-01-01", "2021-12-31"),
        ("Diesel",           "Scope 1", 1.74, "tCO2/KL",  "IPCC 2006",      "2022-01-01", "2022-12-31"),
        ("Diesel",           "Scope 1", 1.70, "tCO2/KL",  "IPCC 2006",      "2021-01-01", "2021-12-31"),
    ], columns=["activity_name","scope","co2e_value","unit","source","valid_from","valid_to"])
 
    # ── Combine all and insert ──
    all_factors = pd.concat([scope1_factors, scope2_factors, expired], ignore_index=True)
    all_factors.to_sql("EmissionFactors", conn, if_exists="append", index=False)
 
    conn.commit()
    print(f" EmissionFactors  : {len(all_factors)} rows "
          f"({len(scope1_factors)} S1 + {len(scope2_factors)} S2 + {len(expired)} expired)")

# ─────────────────────────────────────────────
#  INSERT Scope 1 EmissionRecords
# ─────────────────────────────────────────────
def insert_scope1_records(conn, df1):
 
    # Get factor_id lookup table from DB
    factor_map = pd.read_sql(
        "SELECT id, activity_name FROM EmissionFactors WHERE scope='Scope 1'",
        conn
    ).set_index("activity_name")["id"].to_dict()
 
    scope1 = df1.rename(columns={
        "Section"            : "section",
        "Material"           : "material",
        "Unit of Material"   : "unit",
        "Year/Timeline"      : "quarter",
        "Q1 Quantity"        : "quantity",
        "GHG Emission (tCO2)": "ghg_emission",
    }).copy()
 
    scope1["scope"]         = "Scope 1"
    scope1["factor_id"]     = scope1["material"].map(factor_map)
    scope1["activity_date"] = scope1["quarter"].map(QUARTER_DATE)
    scope1["is_overridden"] = 0
 
    cols = ["factor_id","scope","section","material","unit",
            "quantity","ghg_emission","quarter","activity_date","is_overridden"]
 
    scope1[cols].to_sql("EmissionRecords", conn, if_exists="append", index=False)
    conn.commit()
    print(f" Scope 1 Records  : {len(scope1)} rows")
 
 
# ─────────────────────────────────────────────
#  INSERT Scope 2 EmissionRecords
# ─────────────────────────────────────────────
def insert_scope2_records(conn, df2):
 
    factor_map = pd.read_sql(
        "SELECT id, activity_name FROM EmissionFactors WHERE scope='Scope 2'",
        conn
    ).set_index("activity_name")["id"].to_dict()
 
    scope2 = df2.copy()
    scope2["material"]      = df2["Energy Type"] + " - " + df2["Supplier/Source"]
    scope2["section"]       = df2["Section/Process"]
    scope2["unit"]          = df2["Unit"]
    scope2["quantity"]      = df2["Energy Consumed"]
    scope2["ghg_emission"]  = df2["Scope 2 Emissions (tCO₂)"]
    scope2["quarter"]       = df2["Quarter"]
    scope2["scope"]         = "Scope 2"
    scope2["factor_id"]     = scope2["material"].map(factor_map)
    scope2["activity_date"] = scope2["quarter"].map(QUARTER_DATE)
    scope2["is_overridden"] = 0
 
    cols = ["factor_id","scope","section","material","unit",
            "quantity","ghg_emission","quarter","activity_date","is_overridden"]
 
    scope2[cols].to_sql("EmissionRecords", conn, if_exists="append", index=False)
    conn.commit()
    print(f" Scope 2 Records  : {len(scope2)} rows")
 
 
# ─────────────────────────────────────────────
#  INSERT Scope 3 EmissionRecords
# ─────────────────────────────────────────────
def insert_scope3_records(conn, df3):
 
    scope3 = df3.copy()
 
    # Convert '2024Q1' → 'Q1'
    scope3["quarter"] = df3["Quarter"].str[-2:].str.strip()
    scope3["quarter"] = "Q" + scope3["quarter"].str[-1]
 
    # activity_date from Month column e.g. '2024-01' → '2024-01-01'
    scope3["activity_date"] = df3["Month"].astype(str) + "-01"
 
    scope3["section"]      = df3["Scope 3 Category"]
    scope3["material"]     = df3["Activity Description"]
    scope3["unit"]         = df3["Unit of Activity"]
    scope3["quantity"]     = df3["Quantity"]
    scope3["ghg_emission"] = df3["Scope 3 Emissions (tCO2)"]
    scope3["scope"]        = "Scope 3"
    scope3["factor_id"]    = None
    scope3["is_overridden"]= 0
 
    cols = ["factor_id","scope","section","material","unit",
            "quantity","ghg_emission","quarter","activity_date","is_overridden"]
 
    scope3[cols].to_sql("EmissionRecords", conn, if_exists="append", index=False)
    conn.commit()
    print(f" Scope 3 Records  : {len(scope3)} rows")

# ─────────────────────────────────────────────
#  INSERT BusinessMetrics
# ─────────────────────────────────────────────
def insert_business_metrics(conn):
 
    metrics = pd.DataFrame([
        ('2024-03-31', 'Steel Produced',  50000,       'tonnes'),
        ('2024-06-30', 'Steel Produced',  48000,       'tonnes'),
        ('2024-09-30', 'Steel Produced',  52000,       'tonnes'),
        ('2024-12-31', 'Steel Produced',  47000,       'tonnes'),
        ('2024-03-31', 'Total Employees', 1200,        'persons'),
        ('2024-06-30', 'Total Employees', 1210,        'persons'),
        ('2024-09-30', 'Total Employees', 1195,        'persons'),
        ('2024-12-31', 'Total Employees', 1220,        'persons'),
        ('2024-03-31', 'Revenue',         4200000000,  'INR'),
        ('2024-06-30', 'Revenue',         4450000000,  'INR'),
        ('2024-09-30', 'Revenue',         4100000000,  'INR'),
        ('2024-12-31', 'Revenue',         4600000000,  'INR'),
    ], columns=["metric_date","metric_name","value","unit"])
 
    metrics.to_sql("BusinessMetrics", conn, if_exists="append", index=False)
    conn.commit()
    print(f" BusinessMetrics  : {len(metrics)} rows")
 
   

def main():
    try:
        conn = create_connection()
        create_tables(conn)
        print("Database and tables created successfully.")
        scope1_rows,scope2_rows ,scope3_rows=read_file()
        insert_emission_factors(conn, scope1_rows, scope2_rows)
        insert_scope1_records(conn, scope1_rows)
        insert_scope2_records(conn, scope2_rows)
        insert_scope3_records(conn, scope3_rows)
        insert_business_metrics(conn)
    except sqlite3.Error as e:
        print(f"An error occurred: {e}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
    finally:
        if conn:
            conn.close()

if __name__ == "__main__": 
    main()