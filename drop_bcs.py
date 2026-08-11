import sqlite3  
conn = sqlite3.connect('healthcare.db')  
conn.execute('DROP TABLE IF EXISTS broker_commission_scales')  
conn.execute('''CREATE TABLE broker_commission_scales (id INTEGER NOT NULL PRIMARY KEY, plan_option_id INTEGER, member_type VARCHAR(17) NOT NULL, commission_amount_cents INTEGER NOT NULL, vat_inclusive BOOLEAN NOT NULL DEFAULT 1, effective_date DATE NOT NULL, end_date DATE, regulatory_max_cents INTEGER, notes TEXT, scheme_id INTEGER NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, created_by INTEGER, updated_by INTEGER)''')  
conn.commit()  
conn.close()  
