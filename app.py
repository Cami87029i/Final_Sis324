import os
import sqlite3
from flask import Flask, request, jsonify, render_template, send_from_directory
from datetime import datetime, timedelta

app = Flask(__name__)
app.json.sort_keys = False

# Database path setup
DB_DIR = "/data"
if os.path.exists(DB_DIR):
    # Production with persistent disk on Render
    DB_PATH = os.path.join(DB_DIR, "cfms_petrol.db")
else:
    # Local development path
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cfms_petrol.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    db_dir_path = os.path.dirname(DB_PATH)
    if db_dir_path and not os.path.exists(db_dir_path):
        os.makedirs(db_dir_path, exist_ok=True)
        
    conn = get_db()
    cursor = conn.cursor()
    
    # Create tables
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS empresa_configuracion (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre_estacion TEXT NOT NULL,
        nit TEXT NOT NULL,
        direccion TEXT NOT NULL,
        ciudad TEXT NOT NULL,
        datos_contacto TEXT NOT NULL,
        factor_holgura REAL NOT NULL,
        cupo_base_nuevo_cliente REAL NOT NULL
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tanques (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        identificador_tanque TEXT NOT NULL UNIQUE,
        tipo_carburante TEXT NOT NULL CHECK(tipo_carburante IN ('Gasolina', 'Diésel')),
        capacidad_maxima REAL NOT NULL,
        stock_minimo_seguridad REAL NOT NULL,
        stock_actual REAL NOT NULL DEFAULT 0.0
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS clientes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cedula_nit TEXT NOT NULL UNIQUE,
        nombre_razon_social TEXT NOT NULL,
        tipo_cliente TEXT NOT NULL CHECK(tipo_cliente IN ('Particular', 'Transporte Público', 'Empresa')),
        estado TEXT NOT NULL CHECK(estado IN ('Activo', 'Suspendido'))
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS vehiculos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        placa TEXT NOT NULL UNIQUE,
        id_cliente INTEGER NOT NULL,
        FOREIGN KEY (id_cliente) REFERENCES clientes(id) ON DELETE CASCADE
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS operadores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre_completo TEXT NOT NULL,
        usuario TEXT NOT NULL UNIQUE,
        contrasenia TEXT NOT NULL
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ingresos_combustible (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_tanque INTEGER NOT NULL,
        cantidad_litros REAL NOT NULL,
        nro_factura_remision TEXT NOT NULL,
        fecha_hora DATETIME NOT NULL,
        FOREIGN KEY (id_tanque) REFERENCES tanques(id) ON DELETE CASCADE
    );
    """)
    
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ventas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        id_vehiculo INTEGER NOT NULL,
        id_tanque INTEGER NOT NULL,
        id_operador INTEGER NOT NULL,
        cantidad_litros REAL NOT NULL,
        fecha_hora DATETIME NOT NULL,
        FOREIGN KEY (id_vehiculo) REFERENCES vehiculos(id) ON DELETE CASCADE,
        FOREIGN KEY (id_tanque) REFERENCES tanques(id) ON DELETE CASCADE,
        FOREIGN KEY (id_operador) REFERENCES operadores(id) ON DELETE CASCADE
    );
    """)
    
    # Triggers for ingresos_combustible
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ingresos_insert AFTER INSERT ON ingresos_combustible
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual + NEW.cantidad_litros WHERE id = NEW.id_tanque;
    END;
    """)
    
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ingresos_update AFTER UPDATE ON ingresos_combustible
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual - OLD.cantidad_litros + NEW.cantidad_litros WHERE id = NEW.id_tanque;
    END;
    """)
    
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ingresos_delete AFTER DELETE ON ingresos_combustible
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual - OLD.cantidad_litros WHERE id = OLD.id_tanque;
    END;
    """)
    
    # Triggers for ventas
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ventas_insert AFTER INSERT ON ventas
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual - NEW.cantidad_litros WHERE id = NEW.id_tanque;
    END;
    """)
    
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ventas_update AFTER UPDATE ON ventas
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual + OLD.cantidad_litros - NEW.cantidad_litros WHERE id = NEW.id_tanque;
    END;
    """)
    
    cursor.execute("""
    CREATE TRIGGER IF NOT EXISTS trg_ventas_delete AFTER DELETE ON ventas
    BEGIN
      UPDATE tanques SET stock_actual = stock_actual + OLD.cantidad_litros WHERE id = OLD.id_tanque;
    END;
    """)
    
    # Seed default config
    cursor.execute("SELECT COUNT(*) FROM empresa_configuracion")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
        INSERT INTO empresa_configuracion (nombre_estacion, nit, direccion, ciudad, datos_contacto, factor_holgura, cupo_base_nuevo_cliente)
        VALUES ('CFMS Petrol - Sucursal Central', '1029384756', 'Av. Las Américas Nro. 120', 'La Paz', '+591 2 2445566', 0.10, 150.0);
        """)
        
    # Seed default tanques
    cursor.execute("SELECT COUNT(*) FROM tanques")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
        INSERT INTO tanques (identificador_tanque, tipo_carburante, capacidad_maxima, stock_minimo_seguridad, stock_actual)
        VALUES ('Tanque T-01 (Gasolina)', 'Gasolina', 25000.0, 5000.0, 0.0);
        """)
        cursor.execute("""
        INSERT INTO tanques (identificador_tanque, tipo_carburante, capacidad_maxima, stock_minimo_seguridad, stock_actual)
        VALUES ('Tanque T-02 (Diésel)', 'Diésel', 35000.0, 7000.0, 0.0);
        """)
        
    # Seed default operadores
    cursor.execute("SELECT COUNT(*) FROM operadores")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
        INSERT INTO operadores (nombre_completo, usuario, contrasenia)
        VALUES ('Administrador CFMS', 'admin', 'admin123');
        """)
        cursor.execute("""
        INSERT INTO operadores (nombre_completo, usuario, contrasenia)
        VALUES ('Operario Pista Norte', 'operador1', '1234');
        """)
        cursor.execute("""
        INSERT INTO operadores (nombre_completo, usuario, contrasenia)
        VALUES ('Operario Pista Sur', 'operador2', '5678');
        """)

    # Seed default clientes & vehiculos if empty
    cursor.execute("SELECT COUNT(*) FROM clientes")
    if cursor.fetchone()[0] == 0:
        # Client 1: Juan Perez, active, with historic sales
        cursor.execute("""
        INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado)
        VALUES ('7654321', 'Juan Perez Lopez', 'Particular', 'Activo');
        """)
        c1_id = cursor.lastrowid
        cursor.execute("""
        INSERT INTO vehiculos (placa, id_cliente)
        VALUES ('123ABC', ?);
        """, (c1_id,))
        v1_id = cursor.lastrowid

        # Client 2: Suspended
        cursor.execute("""
        INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado)
        VALUES ('9876543', 'Transportes San Juan', 'Transporte Público', 'Suspendido');
        """)
        c2_id = cursor.lastrowid
        cursor.execute("""
        INSERT INTO vehiculos (placa, id_cliente)
        VALUES ('456XYZ', ?);
        """, (c2_id,))

        # Client 3: Active, brand new (no sales)
        cursor.execute("""
        INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado)
        VALUES ('1122334', 'Empresa Constructoras SRL', 'Empresa', 'Activo');
        """)
        c3_id = cursor.lastrowid
        cursor.execute("""
        INSERT INTO vehiculos (placa, id_cliente)
        VALUES ('789DEF', ?);
        """, (c3_id,))

        # Feed initial fuel to the tanks to enable operations
        cursor.execute("""
        INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora)
        VALUES (1, 18000.0, 'FAC-INI-01', ?);
        """, (datetime.now().strftime('%Y-%m-%d %H:%M:%S'),))
        
        cursor.execute("""
        INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora)
        VALUES (2, 22000.0, 'FAC-INI-02', ?);
        """, (datetime.now().strftime('%Y-%m-%d %H:%M:%S'),))

        # Historic sales for Juan Perez to create average limit:
        # 400 liters total in 28 days -> Ps = 100 -> +10% = 110 liters limit
        base_time = datetime.now()
        dates = [
            base_time - timedelta(days=25),
            base_time - timedelta(days=18),
            base_time - timedelta(days=11),
            base_time - timedelta(days=4)
        ]
        liters = [100.0, 120.0, 80.0, 100.0]
        for d, l in zip(dates, liters):
            cursor.execute("""
            INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora)
            VALUES (?, 1, 2, ?, ?);
            """, (v1_id, l, d.strftime('%Y-%m-%d %H:%M:%S')))

    # Recalculate stock
    cursor.execute("""
    UPDATE tanques
    SET stock_actual = (
      COALESCE((SELECT SUM(cantidad_litros) FROM ingresos_combustible WHERE id_tanque = tanques.id), 0) -
      COALESCE((SELECT SUM(cantidad_litros) FROM ventas WHERE id_tanque = tanques.id), 0)
    );
    """)

    conn.commit()
    conn.close()

init_db()

def calculate_weekly_limit(conn, cliente_id):
    cursor = conn.cursor()
    
    # Fetch current config
    cursor.execute("SELECT factor_holgura, cupo_base_nuevo_cliente FROM empresa_configuracion LIMIT 1")
    config = cursor.fetchone()
    factor_holgura = config['factor_holgura'] if config else 0.10
    cupo_base_nuevo_cliente = config['cupo_base_nuevo_cliente'] if config else 150.0
    
    # Get first purchase ever
    cursor.execute("""
        SELECT MIN(v.fecha_hora) 
        FROM ventas v
        JOIN vehiculos ve ON v.id_vehiculo = ve.id
        WHERE ve.id_cliente = ?
    """, (cliente_id,))
    first_purchase_row = cursor.fetchone()
    first_purchase_str = first_purchase_row[0] if first_purchase_row else None
    
    # Get total liters bought in last 28 days
    date_28_days_ago = (datetime.now() - timedelta(days=28)).strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("""
        SELECT SUM(v.cantidad_litros)
        FROM ventas v
        JOIN vehiculos ve ON v.id_vehiculo = ve.id
        WHERE ve.id_cliente = ? AND v.fecha_hora >= ?
    """, (cliente_id, date_28_days_ago))
    total_28_days = cursor.fetchone()[0]
    total_28_days = float(total_28_days) if total_28_days is not None else 0.0

    is_new = False
    if not first_purchase_str:
        is_new = True
    else:
        try:
            first_purchase_dt = datetime.strptime(first_purchase_str, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            first_purchase_dt = datetime.fromisoformat(first_purchase_str.replace("Z", ""))
            
        days_since_first = (datetime.now() - first_purchase_dt).days
        if days_since_first < 7:
            is_new = True

    if is_new or total_28_days == 0.0:
        limite_semanal = cupo_base_nuevo_cliente
        tipo_limite = "Cupo Base (Cliente Nuevo / Sin consumos)"
    else:
        Ps = total_28_days / 4.0
        limite_semanal = Ps * (1.0 + factor_holgura)
        tipo_limite = f"Promedio Semanal ({Ps:.2f}L) + Holgura ({factor_holgura * 100:.0f}%)"
        
    # Calculate current week purchases (last 7 days rolling)
    date_7_days_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("""
        SELECT SUM(v.cantidad_litros)
        FROM ventas v
        JOIN vehiculos ve ON v.id_vehiculo = ve.id
        WHERE ve.id_cliente = ? AND v.fecha_hora >= ?
    """, (cliente_id, date_7_days_ago))
    consumido_semana = cursor.fetchone()[0]
    consumido_semana = float(consumido_semana) if consumido_semana is not None else 0.0
    
    cupo_disponible = max(0.0, limite_semanal - consumido_semana)
    
    return {
        "limite_semanal": round(limite_semanal, 2),
        "consumido_semana": round(consumido_semana, 2),
        "cupo_disponible": round(cupo_disponible, 2),
        "tipo_limite": tipo_limite,
        "is_new_client": is_new
    }

# Flask Routes
@app.route("/")
def index():
    return render_template("index.html")

# Configuration Endpoints
@app.route("/api/config", methods=["GET", "POST"])
def manage_config():
    conn = get_db()
    cursor = conn.cursor()
    if request.method == "POST":
        data = request.json
        try:
            cursor.execute("""
                UPDATE empresa_configuracion
                SET nombre_estacion = ?, nit = ?, direccion = ?, ciudad = ?, datos_contacto = ?, factor_holgura = ?, cupo_base_nuevo_cliente = ?
                WHERE id = 1
            """, (
                data["nombre_estacion"],
                data["nit"],
                data["direccion"],
                data["ciudad"],
                data["datos_contacto"],
                float(data["factor_holgura"]),
                float(data["cupo_base_nuevo_cliente"])
            ))
            conn.commit()
            return jsonify({"success": True, "message": "Configuración actualizada correctamente"})
        except Exception as e:
            return jsonify({"success": False, "error": str(e)}), 400
        finally:
            conn.close()
    else:
        cursor.execute("SELECT * FROM empresa_configuracion WHERE id = 1")
        row = cursor.fetchone()
        conn.close()
        if row:
            return jsonify(dict(row))
        return jsonify({"error": "Configuración no encontrada"}), 404

# Tanques Endpoints
@app.route("/api/tanques", methods=["GET"])
def get_tanques():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tanques")
    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

# Ingresos Endpoints
@app.route("/api/ingresos", methods=["POST"])
def post_ingreso():
    conn = get_db()
    cursor = conn.cursor()
    data = request.json
    try:
        id_tanque = int(data["id_tanque"])
        cantidad_litros = float(data["cantidad_litros"])
        nro_factura = data["nro_factura_remision"]
        fecha_hora = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        # Verify tank exists
        cursor.execute("SELECT * FROM tanques WHERE id = ?", (id_tanque,))
        tanque = cursor.fetchone()
        if not tanque:
            return jsonify({"success": False, "error": "El tanque seleccionado no existe"}), 404
            
        # Insert fuel replenishment
        cursor.execute("""
            INSERT INTO ingresos_combustible (id_tanque, cantidad_litros, nro_factura_remision, fecha_hora)
            VALUES (?, ?, ?, ?)
        """, (id_tanque, cantidad_litros, nro_factura, fecha_hora))
        
        conn.commit()
        return jsonify({"success": True, "message": f"Se ingresaron {cantidad_litros} L al {tanque['identificador_tanque']} correctamente."})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400
    finally:
        conn.close()

# Operators & Login Endpoints
@app.route("/api/operadores", methods=["GET"])
def get_operadores():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, nombre_completo, usuario FROM operadores")
    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

@app.route("/api/login", methods=["POST"])
def login_operador():
    conn = get_db()
    cursor = conn.cursor()
    data = request.json
    usuario = data.get("usuario")
    contrasenia = data.get("contrasenia")
    
    cursor.execute("SELECT id, nombre_completo, usuario FROM operadores WHERE usuario = ? AND contrasenia = ?", (usuario, contrasenia))
    operador = cursor.fetchone()
    conn.close()
    
    if operador:
        return jsonify({"success": True, "operador": dict(operador)})
    return jsonify({"success": False, "error": "Credenciales inválidas"}), 401

# Plate verification
@app.route("/api/placa/<placa>", methods=["GET"])
def verify_placa(placa):
    placa_clean = placa.strip().upper()
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT v.id AS vehiculo_id, v.placa, c.id AS cliente_id, c.cedula_nit, c.nombre_razon_social, c.tipo_cliente, c.estado
        FROM vehiculos v
        JOIN clientes c ON v.id_cliente = c.id
        WHERE v.placa = ?
    """, (placa_clean,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return jsonify({"registered": False, "placa": placa_clean})
        
    client_id = row["cliente_id"]
    limits = calculate_weekly_limit(conn, client_id)
    conn.close()
    
    return jsonify({
        "registered": True,
        "placa": row["placa"],
        "cliente": {
            "id": row["cliente_id"],
            "cedula_nit": row["cedula_nit"],
            "nombre_razon_social": row["nombre_razon_social"],
            "tipo_cliente": row["tipo_cliente"],
            "estado": row["estado"]
        },
        "limite_semanal": limits["limite_semanal"],
        "consumido_semana": limits["consumido_semana"],
        "cupo_disponible": limits["cupo_disponible"],
        "tipo_limite": limits["tipo_limite"],
        "is_new_client": limits["is_new_client"]
    })

# Process sales
@app.route("/api/ventas", methods=["POST"])
def post_venta():
    conn = get_db()
    cursor = conn.cursor()
    data = request.json
    
    try:
        placa = data["placa"].strip().upper()
        id_tanque = int(data["id_tanque"])
        id_operador = int(data["id_operador"])
        cantidad_litros = float(data["cantidad_litros"])
        
        # Verify tank stock
        cursor.execute("SELECT * FROM tanques WHERE id = ?", (id_tanque,))
        tanque = cursor.fetchone()
        if not tanque:
            return jsonify({"success": False, "error": "El tanque seleccionado no existe"}), 404
        if tanque["stock_actual"] < cantidad_litros:
            return jsonify({"success": False, "error": f"Stock insuficiente en el tanque. Stock actual: {tanque['stock_actual']:.2f} L"}), 400
            
        # Verify plate registration
        cursor.execute("""
            SELECT v.id AS vehiculo_id, c.id AS cliente_id, c.estado
            FROM vehiculos v
            JOIN clientes c ON v.id_cliente = c.id
            WHERE v.placa = ?
        """, (placa,))
        vehicle_row = cursor.fetchone()
        
        if not vehicle_row:
            # AUTO REGISTRATION FLOW
            # Needs registration details
            if "cedula_nit" not in data or "nombre_razon_social" not in data or "tipo_cliente" not in data:
                return jsonify({
                    "success": False, 
                    "error": "El vehículo no está registrado. Ingrese los datos del nuevo cliente."
                }), 400
                
            cedula_nit = data["cedula_nit"].strip()
            nombre_razon_social = data["nombre_razon_social"].strip()
            tipo_cliente = data["tipo_cliente"].strip()
            
            # Check if client already exists by NIT
            cursor.execute("SELECT id, estado FROM clientes WHERE cedula_nit = ?", (cedula_nit,))
            existing_client = cursor.fetchone()
            
            if existing_client:
                cliente_id = existing_client["id"]
                if existing_client["estado"] == "Suspendido":
                    return jsonify({"success": False, "error": "El cliente ya existe en el sistema pero su estado es SUSPENDIDO."}), 400
            else:
                # Insert client
                cursor.execute("""
                    INSERT INTO clientes (cedula_nit, nombre_razon_social, tipo_cliente, estado)
                    VALUES (?, ?, ?, 'Activo')
                """, (cedula_nit, nombre_razon_social, tipo_cliente))
                cliente_id = cursor.lastrowid
                
            # Insert vehicle
            cursor.execute("""
                INSERT INTO vehiculos (placa, id_cliente)
                VALUES (?, ?)
            """, (placa, cliente_id))
            id_vehiculo = cursor.lastrowid
            cliente_estado = "Activo"
        else:
            id_vehiculo = vehicle_row["vehiculo_id"]
            cliente_id = vehicle_row["cliente_id"]
            cliente_estado = vehicle_row["estado"]
            
        # Validate client status
        if cliente_estado == "Suspendido":
            return jsonify({"success": False, "error": "Operación denegada. El cliente está SUSPENDIDO."}), 403
            
        # Calculate limits
        limits = calculate_weekly_limit(conn, cliente_id)
        if cantidad_litros > limits["cupo_disponible"]:
            return jsonify({
                "success": False, 
                "error": f"Venta excede el límite permitido. Cupo disponible esta semana: {limits['cupo_disponible']:.2f} Litros"
            }), 400
            
        # Insert Sale
        fecha_hora = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute("""
            INSERT INTO ventas (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora)
            VALUES (?, ?, ?, ?, ?)
        """, (id_vehiculo, id_tanque, id_operador, cantidad_litros, fecha_hora))
        venta_id = cursor.lastrowid
        
        # Fetch configurations to show in ticket
        cursor.execute("SELECT nombre_estacion, nit, direccion, ciudad FROM empresa_configuracion LIMIT 1")
        config = cursor.fetchone()
        nombre_estacion = config["nombre_estacion"] if config else "CFMS Petrol"
        
        # Fetch operator name
        cursor.execute("SELECT nombre_completo FROM operadores WHERE id = ?", (id_operador,))
        operador_row = cursor.fetchone()
        operador_nombre = operador_row["nombre_completo"] if operador_row else "Operador"
        
        # Fetch client data
        cursor.execute("SELECT nombre_razon_social, cedula_nit FROM clientes WHERE id = ?", (cliente_id,))
        client_data = cursor.fetchone()
        
        conn.commit()
        
        # Recalculate limits after transaction for the return data
        post_limits = calculate_weekly_limit(conn, cliente_id)
        
        return jsonify({
            "success": True,
            "message": "Venta procesada con éxito",
            "ticket": {
                "id_venta": venta_id,
                "estacion": nombre_estacion,
                "nro_factura_estacion": config["nit"] if config else "",
                "direccion": f"{config['direccion']}, {config['ciudad']}" if config else "",
                "fecha_hora": fecha_hora,
                "placa": placa,
                "cliente": client_data["nombre_razon_social"] if client_data else "",
                "nit_cliente": client_data["cedula_nit"] if client_data else "",
                "carburante": tanque["tipo_carburante"],
                "tanque": tanque["identificador_tanque"],
                "cantidad_litros": cantidad_litros,
                "operador": operador_nombre,
                "limite_semanal": post_limits["limite_semanal"],
                "consumido_semana": post_limits["consumido_semana"],
                "cupo_disponible": post_limits["cupo_disponible"]
            }
        })
    except Exception as e:
        conn.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    finally:
        conn.close()

# Recent Activity Log
@app.route("/api/ventas/recientes", methods=["GET"])
def get_ventas_recientes():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT v.id, v.cantidad_litros, v.fecha_hora, ve.placa, c.nombre_razon_social, t.tipo_carburante, o.nombre_completo AS operador
        FROM ventas v
        JOIN vehiculos ve ON v.id_vehiculo = ve.id
        JOIN clientes c ON ve.id_cliente = c.id
        JOIN tanques t ON v.id_tanque = t.id
        JOIN operadores o ON v.id_operador = o.id
        ORDER BY v.fecha_hora DESC
        LIMIT 10
    """)
    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

@app.route("/api/ingresos/recientes", methods=["GET"])
def get_ingresos_recientes():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT i.id, i.cantidad_litros, i.nro_factura_remision, i.fecha_hora, t.identificador_tanque, t.tipo_carburante
        FROM ingresos_combustible i
        JOIN tanques t ON i.id_tanque = t.id
        ORDER BY i.fecha_hora DESC
        LIMIT 10
    """)
    rows = cursor.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])

if __name__ == "__main__":
    app.run(debug=True, port=5000)
