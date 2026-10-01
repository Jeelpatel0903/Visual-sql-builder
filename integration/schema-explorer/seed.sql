SET NOCOUNT ON;
GO
IF DB_ID(N'SchemaExplorerFixture') IS NOT NULL
BEGIN
    ALTER DATABASE [SchemaExplorerFixture] SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE [SchemaExplorerFixture];
END;
GO
CREATE DATABASE [SchemaExplorerFixture];
GO
ALTER DATABASE [SchemaExplorerFixture] SET RECOVERY SIMPLE;
GO
USE [SchemaExplorerFixture];
GO
CREATE SCHEMA [sales] AUTHORIZATION [dbo];
GO
CREATE SCHEMA [hr] AUTHORIZATION [dbo];
GO
CREATE TABLE [sales].[Customers] (
    [CustomerId] int IDENTITY(1,1) NOT NULL CONSTRAINT [PK_Customers] PRIMARY KEY,
    [DisplayName] nvarchar(160) NOT NULL,
    [Email] nvarchar(320) NULL,
    [NationalInsurance] nvarchar(32) NULL,
    [CreatedAt] datetime2(3) NOT NULL CONSTRAINT [DF_Customers_CreatedAt] DEFAULT SYSUTCDATETIME(),
    CONSTRAINT [UQ_Customers_Email] UNIQUE ([Email])
);
GO
EXEC sys.sp_addextendedproperty @name=N'MS_Description', @value=N'Customer master data used by Explorer integration tests',
    @level0type=N'SCHEMA', @level0name=N'sales', @level1type=N'TABLE', @level1name=N'Customers';
GO
ADD SENSITIVITY CLASSIFICATION TO [sales].[Customers].[Email]
WITH (LABEL = 'Confidential', INFORMATION_TYPE = 'Contact Info', RANK = MEDIUM);
GO
CREATE TABLE [sales].[Orders] (
    [OrderId] bigint IDENTITY(1,1) NOT NULL CONSTRAINT [PK_Orders] PRIMARY KEY,
    [CustomerId] int NOT NULL,
    [OrderDate] date NOT NULL,
    [Status] varchar(20) NOT NULL CONSTRAINT [CK_Orders_Status] CHECK ([Status] IN ('new','paid','shipped','cancelled')),
    [Total] decimal(18,2) NOT NULL,
    CONSTRAINT [FK_Orders_Customers] FOREIGN KEY ([CustomerId]) REFERENCES [sales].[Customers]([CustomerId]) ON DELETE CASCADE
);
GO
CREATE INDEX [IX_Orders_Customer_Date] ON [sales].[Orders]([CustomerId], [OrderDate] DESC) INCLUDE ([Status], [Total]);
CREATE INDEX [IX_Orders_Customer_Date_Duplicate] ON [sales].[Orders]([CustomerId], [OrderDate] DESC) INCLUDE ([Status], [Total]);
CREATE INDEX [IX_Orders_Open] ON [sales].[Orders]([OrderDate]) INCLUDE ([CustomerId], [Total]) WHERE [Status] IN ('new','paid');
GO
CREATE TABLE [sales].[Warehouses] (
    [RegionCode] char(2) NOT NULL,
    [WarehouseCode] char(4) NOT NULL,
    [Name] nvarchar(120) NOT NULL,
    CONSTRAINT [PK_Warehouses] PRIMARY KEY ([RegionCode], [WarehouseCode])
);
GO
CREATE TABLE [sales].[Inventory] (
    [RegionCode] char(2) NOT NULL,
    [WarehouseCode] char(4) NOT NULL,
    [Sku] varchar(40) NOT NULL,
    [Quantity] int NOT NULL,
    CONSTRAINT [PK_Inventory] PRIMARY KEY ([RegionCode], [WarehouseCode], [Sku]),
    CONSTRAINT [FK_Inventory_Warehouses] FOREIGN KEY ([RegionCode], [WarehouseCode])
        REFERENCES [sales].[Warehouses]([RegionCode], [WarehouseCode])
);
GO
CREATE TABLE [hr].[Employees] (
    [EmployeeId] int IDENTITY(1,1) NOT NULL CONSTRAINT [PK_Employees] PRIMARY KEY,
    [ManagerId] int NULL,
    [Name] nvarchar(120) NOT NULL,
    CONSTRAINT [FK_Employees_Manager] FOREIGN KEY ([ManagerId]) REFERENCES [hr].[Employees]([EmployeeId])
);
GO
CREATE TABLE [sales].[Students] ([StudentId] int NOT NULL CONSTRAINT [PK_Students] PRIMARY KEY, [Name] nvarchar(120) NOT NULL);
CREATE TABLE [sales].[Courses] ([CourseId] int NOT NULL CONSTRAINT [PK_Courses] PRIMARY KEY, [Name] nvarchar(120) NOT NULL);
CREATE TABLE [sales].[Enrollments] (
    [StudentId] int NOT NULL,
    [CourseId] int NOT NULL,
    [EnrolledAt] datetime2 NOT NULL CONSTRAINT [DF_Enrollments_At] DEFAULT SYSUTCDATETIME(),
    CONSTRAINT [PK_Enrollments] PRIMARY KEY ([StudentId], [CourseId]),
    CONSTRAINT [FK_Enrollments_Students] FOREIGN KEY ([StudentId]) REFERENCES [sales].[Students]([StudentId]),
    CONSTRAINT [FK_Enrollments_Courses] FOREIGN KEY ([CourseId]) REFERENCES [sales].[Courses]([CourseId])
);
GO
CREATE TABLE [sales].[NoPrimaryKey] ([LegacyCode] varchar(20) NOT NULL, [Description] nvarchar(200) NULL);
CREATE TABLE [sales].[IsolatedTable] ([Id] int NOT NULL CONSTRAINT [PK_IsolatedTable] PRIMARY KEY, [Value] nvarchar(100) NULL);
GO
CREATE PARTITION FUNCTION [pf_EventDate] (date) AS RANGE RIGHT FOR VALUES ('2025-01-01', '2026-01-01', '2027-01-01');
CREATE PARTITION SCHEME [ps_EventDate] AS PARTITION [pf_EventDate] ALL TO ([PRIMARY]);
CREATE TABLE [sales].[PartitionedEvents] (
    [EventId] bigint NOT NULL,
    [EventDate] date NOT NULL,
    [Payload] nvarchar(400) NULL,
    CONSTRAINT [PK_PartitionedEvents] PRIMARY KEY ([EventDate], [EventId])
) ON [ps_EventDate]([EventDate]);
GO
CREATE VIEW [sales].[OrderSummary] AS
SELECT o.[OrderId], o.[OrderDate], o.[Status], o.[Total], c.[CustomerId], c.[DisplayName]
FROM [sales].[Orders] AS o JOIN [sales].[Customers] AS c ON c.[CustomerId] = o.[CustomerId];
GO
CREATE FUNCTION [sales].[CustomerOrderCount] (@CustomerId int)
RETURNS int AS
BEGIN
    RETURN (SELECT COUNT_BIG(*) FROM [sales].[Orders] WHERE [CustomerId] = @CustomerId);
END;
GO
CREATE FUNCTION [sales].[OrdersForCustomer] (@CustomerId int)
RETURNS TABLE AS RETURN (SELECT [OrderId], [OrderDate], [Status], [Total] FROM [sales].[Orders] WHERE [CustomerId] = @CustomerId);
GO
CREATE PROCEDURE [sales].[GetCustomerOrders] @CustomerId int AS
BEGIN
    SET NOCOUNT ON;
    SELECT * FROM [sales].[OrderSummary] WHERE [CustomerId] = @CustomerId;
END;
GO
CREATE PROCEDURE [sales].[DynamicOrderLookup] @Column sysname AS
BEGIN
    DECLARE @sql nvarchar(max) = N'SELECT TOP (10) ' + QUOTENAME(@Column) + N' FROM sales.Orders';
    EXEC sys.sp_executesql @sql;
END;
GO
CREATE PROCEDURE [sales].[CircularA] AS EXEC [sales].[CircularB];
GO
CREATE PROCEDURE [sales].[CircularB] AS EXEC [sales].[CircularA];
GO
CREATE TRIGGER [sales].[TR_Orders_Audit] ON [sales].[Orders] AFTER INSERT, UPDATE AS
BEGIN
    SET NOCOUNT ON;
    SELECT COUNT_BIG(*) AS [Affected] FROM inserted;
END;
GO
INSERT [sales].[Customers] ([DisplayName], [Email], [NationalInsurance])
VALUES (N'Ada Lovelace', N'ada@example.test', N'QQ123456C'), (N'Grace Hopper', N'grace@example.test', N'QQ654321C');
INSERT [sales].[Orders] ([CustomerId], [OrderDate], [Status], [Total])
VALUES (1, '2026-01-15', 'paid', 125.50), (1, '2026-02-20', 'shipped', 89.00), (2, '2026-03-12', 'new', 42.25);
INSERT [sales].[Warehouses] VALUES ('EU','LON1',N'London'), ('US','NYC1',N'New York');
INSERT [sales].[Inventory] VALUES ('EU','LON1','SKU-001',10), ('US','NYC1','SKU-001',20);
INSERT [sales].[Students] VALUES (1,N'Student One');
INSERT [sales].[Courses] VALUES (1,N'Course One');
INSERT [sales].[Enrollments] ([StudentId],[CourseId]) VALUES (1,1);
GO
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'explorer_limited')
    CREATE LOGIN [explorer_limited] WITH PASSWORD = 'Explorer_Limited!2026', CHECK_POLICY = OFF;
GO
CREATE USER [explorer_limited] FOR LOGIN [explorer_limited];
GRANT CONNECT TO [explorer_limited];
GRANT SELECT ON SCHEMA::[sales] TO [explorer_limited];
GRANT VIEW DEFINITION ON SCHEMA::[sales] TO [explorer_limited];
DENY SELECT ON SCHEMA::[hr] TO [explorer_limited];
GO
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name = N'explorer_metadata')
    CREATE LOGIN [explorer_metadata] WITH PASSWORD = 'Explorer_Metadata!2026', CHECK_POLICY = OFF;
GO
CREATE USER [explorer_metadata] FOR LOGIN [explorer_metadata];
GRANT CONNECT TO [explorer_metadata];
GRANT VIEW DEFINITION TO [explorer_metadata];
GO

