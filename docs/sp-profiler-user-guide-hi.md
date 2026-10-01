# Stored Procedure Profiler: run, test aur use guide

## 1. Desktop application chalana

Do Windows packages `desktop/release` folder mein milte hain:

- `Visual-SQL-Builder-Setup-1.1.6-win-x64-UNSIGNED.exe` normal installation ke
  liye hai.
- `Visual-SQL-Builder-Portable-1.1.6-win-x64-UNSIGNED.exe` bina installation
  direct run karne ke liye hai.

Purana Visual SQL Builder pehle close karein. Installer use kar rahe hain to new
Setup EXE run karke existing installation update karein. Build digitally signed
nahi hai, isliye Windows SmartScreen aaye to file ka path verify karke
**More info > Run anyway** use karna pad sakta hai.

Application data, encrypted connection profiles aur logs yahan rehte hain:

```text
%LOCALAPPDATA%\Visual SQL Builder\
```

## 2. SQL Server connection tayyar karna

1. **Connection** tab kholen.
2. Profile name, SQL Server, database aur authentication details enter karein.
3. Environment mein pehle test ke liye **Development** ya **Test** select karein.
   `Unclassified` connection par profiler execution jaan-bujhkar blocked rehta
   hai.
4. **Test connection** karein, phir profile save/connect karein.
5. Top navigation mein **SP Profiler** kholen.

Profiler SQL Server 2019/2022, Azure SQL Database aur Azure SQL Managed Instance
ke liye bana hai. Login ko target procedure par `EXECUTE` permission chahiye.
Actual plans ke liye `SHOWPLAN` aur advanced sampling/Extended Events ke liye
additional SQL Server permissions DBA se leni pad sakti hain. Permission kam
hone par application automatically Basic ya Plan tier par downgrade karke exact
reason dikhati hai.

## 3. Safe smoke-test procedure

Ye example sirf development/test database mein DBA-approved login se create
karein:

```sql
CREATE OR ALTER PROCEDURE dbo.usp_ProfilerSmokeTest
    @Iterations int = 5,
    @RowsPerStep int = 25
AS
BEGIN
    SET NOCOUNT ON;

    CREATE TABLE #Work
    (
        StepNo int NOT NULL,
        ObjectId int NOT NULL,
        ObjectName sysname NOT NULL
    );

    DECLARE @Step int = 1;

    WHILE @Step <= @Iterations
    BEGIN
        INSERT #Work (StepNo, ObjectId, ObjectName)
        SELECT TOP (@RowsPerStep)
            @Step,
            object_id,
            name
        FROM sys.all_objects
        ORDER BY object_id;

        SET @Step += 1;
    END;

    SELECT StepNo, COUNT_BIG(*) AS RowsInStep
    FROM #Work
    GROUP BY StepNo
    ORDER BY StepNo;

    SELECT TOP (100) StepNo, ObjectId, ObjectName
    FROM #Work
    ORDER BY StepNo, ObjectId;
END;
GO
```

Profiler result-set rows ko retain nahi karta; sirf returned-row aur result-set
counts record karta hai.

## 4. Pehla profiler run

1. **SP Profiler** mein **Existing procedure** select karein.
2. `dbo.usp_ProfilerSmokeTest` choose karein. Parameters automatically load
   ho jayenge.
3. `@Iterations = 5` aur
   `@RowsPerStep = 25` enter karein. SP Diagram ki tarah yahin parameter
   presets save/load kiye ja sakte hain; one-column TVP ke liye **Add value**
   milta hai.
4. **Run and show profile** press karein. App rollback-first mode aur highest
   safely available capture khud select karta hai; koi Transaction/Capture
   configuration required nahi hai.
5. App fresh preflight karke safe run ko
   automatically start karta hai.
6. Result pehle simple **Overview** mein khulta hai. Yahin Total, CPU, Wait,
   Reads, Rows, SQL Server/result-processing time aur top statements ka
   percentage milta hai. Zarurat par **Slow areas**
   ya **Timeline** kholen; technical SQL, statement aur plan views collapsed
   **Technical views** section mein hain. Active run ko **Cancel** kiya ja sakta
   hai.

Pasted procedure test karne ke liye **Paste / .sql** choose karke definition
paste karein, ya `.sql` file import karein. Draft uniquely named connection-local
temporary procedure ke roop mein chalta hai; deployed procedure create/alter
nahi hota. Fidelity warning aaye to preflight ka reason review karein.

## 5. Results samajhna

- **Timeline**: statement order, nesting, duration aur exclusive wall-time.
- **Source**: original SQL par line timing, execution counts aur warnings.
- **Statements**: sortable/filterable operation metrics.
- **Plan**: actual/estimated operators aur row-flow, jab plan permission available
  ho.
- **Findings**: deterministic CPU, I/O, scan, spill, blocking, cardinality,
  repetition aur related bottleneck evidence.
- **History / compare**: previous runs, parameter-fingerprint equality, matched
  deltas, introduced/resolved statements, notes aur labels.
- **Exports**: CSV, JSON, XLSX, PDF aur available raw `.sqlplan`.

Har metric ke saath `measured`, `sampled`, `calculated`, `estimated` ya
`unavailable` provenance hoti hai. `Unavailable` metric application failure nahi
hai; iska matlab SQL Server ne required evidence/permission expose nahi ki.

## 6. Production safety

- Production par default **Rollback** use karein.
- Commit tabhi available hoga jab deployment commit flag, SQL permission aur
  `profiler_operator`/`profiler_admin` role sab allow karein.
- Production commit ke liye one-time confirmation aur exact
  `PRODUCTION <database> <procedure>` phrase required hai.
- External calls, linked servers, mail, Service Broker, unsafe dynamic SQL ya
  procedure-owned transaction control safe rollback ko unavailable kar sakte
  hain.

## 7. Quick acceptance checklist

- Application start par React rendering-error screen na aaye.
- Connection se pehle SP Profiler tab safely open ho.
- Unclassified profile clear classification message dikhaye.
- Development/test profile par preflight complete ho.
- Smoke procedure Basic aur highest permitted tier mein complete ho.
- Timeline/source/statements render hon aur result-row values history mein na hon.
- Browser/desktop refresh ke baad run history available rahe.
- Cancelled run terminal `cancelled` state dikhaye.
- JSON/CSV export download ho.

## 8. Problem aaye to

1. Confirm karein ki latest rebuilt EXE use ho raha hai.
2. Application close karke dobara open karein.
3. Connection environment aur SQL permissions verify karein.
4. Desktop log kholen:

```text
%LOCALAPPDATA%\Visual SQL Builder\logs\desktop.log
```

5. Technical permissions, cleanup aur recovery details ke liye
   `docs/sp-profiler-runbook.md` dekhein.
