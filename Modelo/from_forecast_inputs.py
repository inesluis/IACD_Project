import pandas as pd
from pathlib import Path

df = pd.read_parquet("/home/luis/Desktop/IACD_Project/data/forecasts/run_date=2026-11-27/demo_coimbra.parquet")
    print(df.head())
