-- Creates a separate table for Section B scores. Existing tables are untouched.
-- Run this script while connected to Oracle as the FPADS user.

DECLARE
    table_count NUMBER;
BEGIN
    SELECT COUNT(*)
    INTO table_count
    FROM USER_TABLES
    WHERE TABLE_NAME = 'FPADS_SECTION_B_SCORES';

    IF table_count = 0 THEN
        EXECUTE IMMEDIATE q'~
            CREATE TABLE FPADS_SECTION_B_SCORES (
                FACULTY_ID VARCHAR2(100) NOT NULL,
                TEACHING_PROCESS NUMBER(10,2) NOT NULL,
                STUDENT_FEEDBACK NUMBER(10,2) NOT NULL,
                RESULTS NUMBER(10,2) NOT NULL,
                THEORY_FILES NUMBER(10,2) NOT NULL,
                PRACTICAL_FILES NUMBER(10,2) NOT NULL,
                RAW_TOTAL NUMBER(12,2) NOT NULL,
                FINAL_SCORE NUMBER(10,2) NOT NULL,
                UPDATED_AT TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
                CONSTRAINT PK_FPADS_SECTION_B PRIMARY KEY (FACULTY_ID)
            )
        ~';
    END IF;
END;
/