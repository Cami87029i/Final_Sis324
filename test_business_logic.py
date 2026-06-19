import unittest
import os
import sqlite3
from datetime import datetime, timedelta
from app import calculate_weekly_limit

class TestCFMSPetrolBusinessLogic(unittest.TestCase):
    
    def setUp(self):
        # Create an in-memory SQLite database for test speed and isolation
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.cursor = self.conn.cursor()
        
        # Build Schema
        self.cursor.execute("""
        CREATE TABLE empresa_configuracion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre_estacion TEXT, nit TEXT, direccion TEXT, ciudad TEXT, datos_contacto TEXT,
            factor_holgura REAL, cupo_base_nuevo_cliente REAL
        );
        """)
        self.cursor.execute("""
        CREATE TABLE tanques (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            identificador_tanque TEXT UNIQUE, tipo_carburante TEXT,
            capacidad_maxima REAL, stock_minimo_seguridad REAL, stock_actual REAL DEFAULT 0.0
        );
        """)
        self.cursor.execute("""
        CREATE TABLE clientes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cedula_nit TEXT UNIQUE, nombre_razon_social TEXT, tipo_cliente TEXT, estado TEXT
        );
        """)
        self.cursor.execute("""
        CREATE TABLE vehiculos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, placa TEXT UNIQUE, id_cliente INTEGER,
            FOREIGN KEY (id_cliente) REFERENCES clientes(id)
        );
        """)
        self.cursor.execute("""
        CREATE TABLE operadores (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nombre_completo TEXT, usuario TEXT UNIQUE, contrasenia TEXT
        );
        """)
        self.cursor.execute("""
        CREATE TABLE ingresos_combustible (
            id INTEGER PRIMARY KEY AUTOINCREMENT, id_tanque INTEGER, cantidad_litros REAL,
            nro_factura_remision TEXT, fecha_hora DATETIME,
            FOREIGN KEY (id_tanque) REFERENCES tanques(id)
        );
        """)
        self.cursor.execute("""
        CREATE TABLE ventas (
            id INTEGER PRIMARY KEY AUTOINCREMENT, id_vehiculo INTEGER, id_tanque INTEGER, id_operador INTEGER,
            cantidad_litros REAL, fecha_hora DATETIME,
            FOREIGN KEY (id_vehiculo) REFERENCES vehiculos(id),
            FOREIGN KEY (id_tanque) REFERENCES tanques(id),
            FOREIGN KEY (id_operador) REFERENCES operadores(id)
        );
        """)
        
        # Add Triggers
        self.cursor.execute("""
        CREATE TRIGGER trg_ingresos_insert AFTER INSERT ON ingresos_combustible
        BEGIN
          UPDATE tanques SET stock_actual = stock_actual + NEW.cantidad_litros WHERE id = NEW.id_tanque;
        END;
        """)
        self.cursor.execute("""
        CREATE TRIGGER trg_ventas_insert AFTER INSERT ON ventas
        BEGIN
          UPDATE tanques SET stock_actual = stock_actual - NEW.cantidad_litros WHERE id = NEW.id_tanque;
        END;
        """)
        
        # Insert Default Config
        self.cursor.execute("""
        INSERT INTO empresa_configuracion (nombre_estacion, nit, direccion, ciudad, datos_contacto, factor_holgura, cupo_base_nuevo_cliente)
        VALUES ('CFMS Petrol Test', '111', 'Calle Test', 'Sucre', '111', 0.10, 150.0);
        """)
        
        # Insert Default Tank
        self.cursor.execute("""
        INSERT INTO tanques (identificador_tanque, tipo_carburante, capacidad_maxima, stock_minimo_seguridad, stock_actual)
        VALUES ('T-01', 'Gasolina', 10000.0, 2000.0, 0.0);
        """)
        self.tank_id = self.cursor.lastrowid
        
        # Operator
        self.cursor.execute("""
        INSERT INTO operadores (nombre_completo, usuario, contrasenia)
        VALUES ('Operador', 'op1', '123');
        """)
        self.op_id = self.cursor.lastrowid
        
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_new_client_limit(self):
        """A new client with no purchases should receive the base quota (150 L) as limit."""
        # Insert new client
        self.cursor.execute("INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado) VALUES ('123', 'Client 1', 'Particular', 'Activo')")
        c_id = self.cursor.lastrowid
        
        limits = calculate_weekly_limit(self.conn, c_id)
        self.assertEqual(limits["limite_semanal"], 150.0)
        self.assertEqual(limits["consumido_semana"], 0.0)
        self.assertEqual(limits["cupo_disponible"], 150.0)
        self.assertTrue(limits["is_new_client"])

    def test_first_week_consumption_limit(self):
        """A client who started buying less than 7 days ago is still a new client and gets the base quota."""
        # Insert client & vehicle
        self.cursor.execute("INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado) VALUES ('123', 'Client 1', 'Particular', 'Activo')")
        c_id = self.cursor.lastrowid
        self.cursor.execute("INSERT INTO vehiculos (placa, id_cliente) VALUES ('XYZ', ?)", (c_id,))
        v_id = self.cursor.lastrowid
        
        # Add a replenishment to tank
        self.cursor.execute("INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora) VALUES (?, 1000.0, 'F1', ?)",
                            (self.tank_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        
        # Insert a purchase 3 days ago (first purchase)
        date_3_days_ago = (datetime.now() - timedelta(days=3)).strftime('%Y-%m-%d %H:%M:%S')
        self.cursor.execute("INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora) VALUES (?, ?, ?, 40.0, ?)",
                            (v_id, self.tank_id, self.op_id, date_3_days_ago))
        self.conn.commit()

        limits = calculate_weekly_limit(self.conn, c_id)
        # Even though they have purchases, their first purchase is < 7 days ago
        self.assertEqual(limits["limite_semanal"], 150.0)
        self.assertEqual(limits["consumido_semana"], 40.0) # Consumed within 7 days rolling
        self.assertEqual(limits["cupo_disponible"], 110.0) # 150 - 40
        self.assertTrue(limits["is_new_client"])

    def test_weekly_average_consumption_limit(self):
        """A client active for > 7 days gets calculated limit based on 28 days history / 4 * (1 + holgura)."""
        # Insert client & vehicle
        self.cursor.execute("INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado) VALUES ('123', 'Client 1', 'Particular', 'Activo')")
        c_id = self.cursor.lastrowid
        self.cursor.execute("INSERT INTO vehiculos (placa, id_cliente) VALUES ('XYZ', ?)", (c_id,))
        v_id = self.cursor.lastrowid
        
        # Add fuel stock
        self.cursor.execute("INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora) VALUES (?, 2000.0, 'F1', ?)",
                            (self.tank_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        
        # purchases history:
        # First purchase 20 days ago (makes first_purchase > 7 days ago) -> 160 Liters
        # Second purchase 12 days ago -> 120 Liters
        # Total in 28 days = 280 Liters
        # Average (Ps) = 280 / 4 = 70 Liters
        # Limit = 70 * (1 + 0.10 holgura) = 77 Liters
        date_20_ago = (datetime.now() - timedelta(days=20)).strftime('%Y-%m-%d %H:%M:%S')
        date_12_ago = (datetime.now() - timedelta(days=12)).strftime('%Y-%m-%d %H:%M:%S')
        
        self.cursor.execute("INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora) VALUES (?, ?, ?, 160.0, ?)",
                            (v_id, self.tank_id, self.op_id, date_20_ago))
        self.cursor.execute("INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora) VALUES (?, ?, ?, 120.0, ?)",
                            (v_id, self.tank_id, self.op_id, date_12_ago))
        self.conn.commit()

        limits = calculate_weekly_limit(self.conn, c_id)
        self.assertEqual(limits["limite_semanal"], 77.0)
        # Consumed in last 7 days is 0.0 (since purchases were 20 and 12 days ago)
        self.assertEqual(limits["consumido_semana"], 0.0)
        self.assertEqual(limits["cupo_disponible"], 77.0)
        self.assertFalse(limits["is_new_client"])

        # If they buy 30 liters today:
        today_date = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        self.cursor.execute("INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora) VALUES (?, ?, ?, 30.0, ?)",
                            (v_id, self.tank_id, self.op_id, today_date))
        self.conn.commit()

        limits2 = calculate_weekly_limit(self.conn, c_id)
        # Total in 28 days is now 280 + 30 = 310. Ps = 310 / 4 = 77.5. Limit = 77.5 * 1.1 = 85.25 L
        self.assertEqual(limits2["limite_semanal"], 85.25)
        # Consumed in last 7 days is 30.0 L
        self.assertEqual(limits2["consumido_semana"], 30.0)
        # Cupo available is 85.25 - 30.0 = 55.25 L
        self.assertEqual(limits2["cupo_disponible"], 55.25)

    def test_triggers_and_stock(self):
        """The trigger must update tank stock when ingress and sale occur."""
        # Check starting stock
        self.cursor.execute("SELECT stock_actual FROM tanques WHERE id = ?", (self.tank_id,))
        self.assertEqual(self.cursor.fetchone()["stock_actual"], 0.0)
        
        # Insert Replenishment of 1500L
        self.cursor.execute("INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora) VALUES (?, 1500.0, 'F1', ?)",
                            (self.tank_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        
        self.cursor.execute("SELECT stock_actual FROM tanques WHERE id = ?", (self.tank_id,))
        self.assertEqual(self.cursor.fetchone()["stock_actual"], 1500.0)

        # Sell 400L
        self.cursor.execute("INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado) VALUES ('11', 'C', 'Particular', 'Activo')")
        c_id = self.cursor.lastrowid
        self.cursor.execute("INSERT INTO vehiculos (placa, id_cliente) VALUES ('XYZ', ?)", (c_id,))
        v_id = self.cursor.lastrowid
        
        self.cursor.execute("INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora) VALUES (?, ?, ?, 400.0, ?)",
                            (v_id, self.tank_id, self.op_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
        
        self.cursor.execute("SELECT stock_actual FROM tanques WHERE id = ?", (self.tank_id,))
        self.assertEqual(self.cursor.fetchone()["stock_actual"], 1100.0)

if __name__ == '__main__':
    unittest.main()
