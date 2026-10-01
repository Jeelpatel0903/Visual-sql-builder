USE [SchemaExplorerFixture];
GO
CREATE TABLE [sales].[ConcurrentDdlProbe] ([Id] int NOT NULL);
WAITFOR DELAY '00:00:01';
DROP TABLE [sales].[ConcurrentDdlProbe];
GO
