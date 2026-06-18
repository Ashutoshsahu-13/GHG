# GHG Emissions Management System
## Overview

This project is a Greenhouse Gas (GHG) Emissions Management System built using FastAPI, SQLite, Pandas, and Html,css and javascript.

The system manages Scope 1, Scope 2, and Scope 3 emissions data, stores emission factors, calculates GHG emissions, tracks business metrics, and provides ESG analytics through REST APIs and a dashboard.

The dashboard visualizes:
- Emission Intensity KPI
- Year-over-Year Emissions
- Emission Hotspots
- Monthly Emission Trends
- Add Scope 1 Record
- Add Business Metric

## Features

- Import emission data from Excel
- Store emission factors and emission records
- Historical emission factor support
- Scope 1 emission submission API
- Business metric submission API
- Emission intensity calculations
- Emission hotspot analysis
- Monthly trend analytics
- Single-page dashboard using Chart.js

## Tech Stack

Backend:
- FastAPI
- SQLite
- Pandas


Frontend:
- HTML
- CSS
- JavaScript
- Chart.js

Data Processing:
- Pandas
- OpenPyXL

## Database Schema

### EmissionFactors
Stores emission factors and validity periods.

### EmissionRecords
Stores Scope 1, Scope 2, and Scope 3 emissions.

### BusinessMetrics
Stores production, revenue, and employee metrics.

### AuditLog
Stores manual emission overrides.

## Project Structure

project/
``` text
│
├── main.py
├── database.py
├── dashboard.html
├── GHG.db
├── GHG Sheet.xlsx
├── Dockerfile
├── requirements.txt
└── README.md
```
## Setup

### Clone Repository

git clone <https://github.com/Ashutoshsahu-13/GHG.git>

cd project

### Install Dependencies

pip install -r requirements.txt

### Run Application

uvicorn main:app --reload

## APIs

### Emissions

POST /emissions/scope1

POST /emissions/scope2

PUT /emissions/{record_id}/override

GET /audit-log

### Business Metrics

POST /metrics

### Analytics

GET /analytics/intensity

GET /analytics/yoy

GET /analytics/hotspot

GET /analytics/trend

## Dashboard

Open:

http://localhost:8000/dashboard

Available Visualizations:

- KPI Cards
- Stacked YoY Emissions Chart
- Emission Hotspot Doughnut Chart
- Monthly Trend Line Chart
- Add Scope 1 Record
- Add Business Metric