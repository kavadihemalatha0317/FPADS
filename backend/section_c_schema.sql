-- Creates a separate Section C storage table. Existing FPADS tables are untouched.
-- Run this script while connected to Oracle as the FPADS user.

DECLARE
    table_count NUMBER;
BEGIN
    SELECT COUNT(*)
    INTO table_count
    FROM USER_TABLES
    WHERE TABLE_NAME = 'FPADS_SECTION_C_DATA';

    IF table_count = 0 THEN
        EXECUTE IMMEDIATE q'~
            CREATE TABLE FPADS_SECTION_C_DATA (
                FACULTY_ID VARCHAR2(100) NOT NULL,
                SECTION_C_JSON CLOB NOT NULL,
                TOTAL_SCORE NUMBER(8,2) DEFAULT 0 NOT NULL,
                UPDATED_AT TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
                CONSTRAINT PK_FPADS_SECTION_C_DATA PRIMARY KEY (FACULTY_ID)
            )
        ~';
    END IF;
END;
/
