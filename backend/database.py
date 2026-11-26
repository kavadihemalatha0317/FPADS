import oracledb

oracledb.init_oracle_client(
    lib_dir=r"C:\oracle\instantclient_23_26"
)

def get_connection():
    connection = oracledb.connect(
        user="FPADS",
        password="Fpads123",
        dsn="localhost:1521/xe"
    )
    return connection