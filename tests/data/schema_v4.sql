-- Database written by release candidate 1.0.0rc1 (commit 4da4b77) from the synthetic examples.
BEGIN TRANSACTION;
CREATE TABLE issue (
    id INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshot(id),
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    row_number INTEGER,
    field TEXT
);
INSERT INTO "issue" VALUES(1,2,'duplicate_sku','error','SKU GL-201 appears on rows 6, 7. No row was chosen over the others.',6,'sku');
INSERT INTO "issue" VALUES(2,2,'duplicate_sku','error','SKU GL-201 appears on rows 6, 7. No row was chosen over the others.',7,'sku');
INSERT INTO "issue" VALUES(3,2,'invalid_cost','error','The cost ''TBC'' is not a recognizable amount.',8,'cost');
INSERT INTO "issue" VALUES(4,2,'missing_sku','error','The SKU is empty.',10,'sku');
CREATE TABLE record (
    snapshot_id INTEGER NOT NULL REFERENCES snapshot(id),
    row_number INTEGER NOT NULL,
    sku TEXT,
    cost TEXT,
    name TEXT,
    barcode TEXT,
    brand TEXT,
    category TEXT,
    description TEXT,
    msrp TEXT,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, row_number)
) WITHOUT ROWID;
INSERT INTO "record" VALUES(1,2,'00101','4.50','Stoneware Mug','000000001011',NULL,'Kitchen',NULL,'12.00','["00101", "Stoneware Mug", "$4.50", "000000001011", "Kitchen", "12.00"]');
INSERT INTO "record" VALUES(1,3,'00102','18.00','Enamel Kettle','000000001028',NULL,'Kitchen',NULL,'42.00','["00102", "Enamel Kettle", "$18.00", "000000001028", "Kitchen", "42.00"]');
INSERT INTO "record" VALUES(1,4,'00103','3.25','Linen Tea Towel','000000001035',NULL,'Kitchen',NULL,'9.50','["00103", "Linen Tea Towel", "$3.25", "000000001035", "Kitchen", "9.50"]');
INSERT INTO "record" VALUES(1,5,'00104','14.75','Oak Serving Board, Large','000000001042',NULL,'Kitchen',NULL,'38.00','["00104", "Oak Serving Board, Large", "$14.75", "000000001042", "Kitchen", "38.00"]');
INSERT INTO "record" VALUES(1,6,'GL-200','9.10','Glass Carafe','000000002001',NULL,'Glassware',NULL,'24.00','["GL-200", "Glass Carafe", "$9.10", "000000002001", "Glassware", "24.00"]');
INSERT INTO "record" VALUES(1,7,'GL-201','11.40','Tumbler Set','000000002018',NULL,'Glassware',NULL,'29.00','["GL-201", "Tumbler Set", "$11.40", "000000002018", "Glassware", "29.00"]');
INSERT INTO "record" VALUES(1,8,'GL-202','2.80','Bud Vase','000000002025',NULL,'Glassware',NULL,'8.00','["GL-202", "Bud Vase", "$2.80", "000000002025", "Glassware", "8.00"]');
INSERT INTO "record" VALUES(1,9,'CN-310','5.60','Soy Candle','000000003107',NULL,'Home',NULL,'16.00','["CN-310", "Soy Candle", "$5.60", "000000003107", "Home", "16.00"]');
INSERT INTO "record" VALUES(1,10,'CN-311','4.20','Beeswax Tapers','000000003114',NULL,'Home',NULL,'13.00','["CN-311", "Beeswax Tapers", "$4.20", "000000003114", "Home", "13.00"]');
INSERT INTO "record" VALUES(1,11,'TX-400','1020.00','Wool Throw','000000004005',NULL,'Textiles',NULL,'2400.00','["TX-400", "Wool Throw", "$1,020.00", "000000004005", "Textiles", "2400.00"]');
INSERT INTO "record" VALUES(2,2,'00101','4.95','Stoneware Mug','000000001011',NULL,'Kitchen',NULL,'12','["00101", "Stoneware Mug", "4.95", "000000001011", "Kitchen", "12"]');
INSERT INTO "record" VALUES(2,3,'00102','16.5','Enamel Kettle','000000001028',NULL,'Kitchen',NULL,'42','["00102", "Enamel Kettle", "16.5", "000000001028", "Kitchen", "42"]');
INSERT INTO "record" VALUES(2,4,'00103','3.25','Linen Tea Towel','000000001035',NULL,'Kitchen',NULL,'9.5','["00103", "Linen Tea Towel", "3.25", "000000001035", "Kitchen", "9.5"]');
INSERT INTO "record" VALUES(2,5,'GL-200','9.1','Glass Carafe 1L','000000002001',NULL,'Glassware',NULL,'24','["GL-200", "Glass Carafe 1L", "9.1", "000000002001", "Glassware", "24"]');
INSERT INTO "record" VALUES(2,6,'GL-201','11.4','Tumbler Set','000000002018',NULL,'Glassware',NULL,'29','["GL-201", "Tumbler Set", "11.4", "000000002018", "Glassware", "29"]');
INSERT INTO "record" VALUES(2,7,'GL-201','12.9','Tumbler Set of 6','000000002018',NULL,'Glassware',NULL,'32','["GL-201", "Tumbler Set of 6", "12.9", "000000002018", "Glassware", "32"]');
INSERT INTO "record" VALUES(2,8,'GL-202',NULL,'Bud Vase','000000002025',NULL,'Glassware',NULL,'8','["GL-202", "Bud Vase", "TBC", "000000002025", "Glassware", "8"]');
INSERT INTO "record" VALUES(2,9,'CN-310','5.6','Soy Candle','000000003107',NULL,'Home',NULL,'16','["CN-310", "Soy Candle", "5.6", "000000003107", "Home", "16"]');
INSERT INTO "record" VALUES(2,10,NULL,'4.2','Beeswax Tapers','000000003114',NULL,'Home',NULL,'13','["", "Beeswax Tapers", "4.2", "000000003114", "Home", "13"]');
INSERT INTO "record" VALUES(2,11,'TX-400','1075.5','Wool Throw','000000004005',NULL,'Textiles',NULL,'2400','["TX-400", "Wool Throw", "1075.5", "000000004005", "Textiles", "2400"]');
INSERT INTO "record" VALUES(2,12,'00105','6.8','Walnut Coaster Set','000000001059',NULL,'Kitchen',NULL,'19','["00105", "Walnut Coaster Set", "6.8", "000000001059", "Kitchen", "19"]');
INSERT INTO "record" VALUES(3,2,'00101','4.50','Stoneware Mug','000000001011',NULL,'Kitchen',NULL,'12.00','["00101", "Stoneware Mug", "$4.50", "000000001011", "Kitchen", "12.00"]');
INSERT INTO "record" VALUES(3,3,'00102','18.00','Enamel Kettle','000000001028',NULL,'Kitchen',NULL,'42.00','["00102", "Enamel Kettle", "$18.00", "000000001028", "Kitchen", "42.00"]');
INSERT INTO "record" VALUES(3,4,'00103','3.25','Linen Tea Towel','000000001035',NULL,'Kitchen',NULL,'9.50','["00103", "Linen Tea Towel", "$3.25", "000000001035", "Kitchen", "9.50"]');
INSERT INTO "record" VALUES(3,5,'00104','14.75','Oak Serving Board, Large','000000001042',NULL,'Kitchen',NULL,'38.00','["00104", "Oak Serving Board, Large", "$14.75", "000000001042", "Kitchen", "38.00"]');
INSERT INTO "record" VALUES(3,6,'GL-200','9.10','Glass Carafe','000000002001',NULL,'Glassware',NULL,'24.00','["GL-200", "Glass Carafe", "$9.10", "000000002001", "Glassware", "24.00"]');
INSERT INTO "record" VALUES(3,7,'GL-201','11.40','Tumbler Set','000000002018',NULL,'Glassware',NULL,'29.00','["GL-201", "Tumbler Set", "$11.40", "000000002018", "Glassware", "29.00"]');
INSERT INTO "record" VALUES(3,8,'GL-202','2.80','Bud Vase','000000002025',NULL,'Glassware',NULL,'8.00','["GL-202", "Bud Vase", "$2.80", "000000002025", "Glassware", "8.00"]');
INSERT INTO "record" VALUES(3,9,'CN-310','5.60','Soy Candle','000000003107',NULL,'Home',NULL,'16.00','["CN-310", "Soy Candle", "$5.60", "000000003107", "Home", "16.00"]');
INSERT INTO "record" VALUES(3,10,'CN-311','4.20','Beeswax Tapers','000000003114',NULL,'Home',NULL,'13.00','["CN-311", "Beeswax Tapers", "$4.20", "000000003114", "Home", "13.00"]');
INSERT INTO "record" VALUES(3,11,'TX-400','1020.00','Wool Throw','000000004005',NULL,'Textiles',NULL,'2400.00','["TX-400", "Wool Throw", "$1,020.00", "000000004005", "Textiles", "2400.00"]');
CREATE TABLE snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_id INTEGER NOT NULL REFERENCES supplier(id),
    imported_at TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    currency TEXT NOT NULL,
    mapping_json TEXT NOT NULL,
    headers_json TEXT NOT NULL,
    record_count INTEGER NOT NULL
);
INSERT INTO "snapshot" VALUES(1,1,'2026-12-31T07:36:28+00:00','northwind_2026-01.csv','cc903c6f0195710bebdf8687043b12edee4abaf3d0ded159fc99a0e5eb0449f3','USD','{"currency": "USD", "decimal_separator": ".", "delimiter": null, "encoding": null, "fields": {"barcode": "UPC", "category": "Dept", "cost": "Wholesale", "msrp": "List Price", "name": "Product", "sku": "Item No."}, "header_row": 1, "sheet": null}','["Item No.", "Product", "Wholesale", "UPC", "Dept", "List Price"]',10);
INSERT INTO "snapshot" VALUES(2,1,'2026-12-31T07:36:28+00:00','northwind_2026-02.xlsx','387f5753d6dc49416e5d6f7bf4731dda60078a4c978f5cb93a7c6412638b9c34','USD','{"currency": "USD", "decimal_separator": ".", "delimiter": null, "encoding": null, "fields": {"barcode": "UPC", "category": "Dept", "cost": "Wholesale", "msrp": "List Price", "name": "Product", "sku": "Item No."}, "header_row": 1, "sheet": null}','["Item No.", "Product", "Wholesale", "UPC", "Dept", "List Price"]',11);
INSERT INTO "snapshot" VALUES(3,1,'2026-12-31T07:36:28+00:00','northwind_2026-01.csv','cc903c6f0195710bebdf8687043b12edee4abaf3d0ded159fc99a0e5eb0449f3','USD','{"currency": "USD", "decimal_separator": ".", "delimiter": null, "encoding": null, "fields": {"barcode": "UPC", "category": "Dept", "cost": "Wholesale", "msrp": "List Price", "name": "Product", "sku": "Item No."}, "header_row": 1, "sheet": null}','["Item No.", "Product", "Wholesale", "UPC", "Dept", "List Price"]',10);
CREATE TABLE snapshot_archive (
    snapshot_id INTEGER PRIMARY KEY REFERENCES snapshot(id),
    archived_at TEXT NOT NULL
);
INSERT INTO "snapshot_archive" VALUES(3,'2026-12-31T07:36:28+00:00');
CREATE TABLE supplier (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);
INSERT INTO "supplier" VALUES(1,'northwind','Northwind Home');
CREATE TABLE supplier_profile (
    supplier_id INTEGER PRIMARY KEY REFERENCES supplier(id),
    mapping_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "supplier_profile" VALUES(1,'{"currency": "USD", "decimal_separator": ".", "delimiter": null, "encoding": null, "fields": {"barcode": "UPC", "category": "Dept", "cost": "Wholesale", "msrp": "List Price", "name": "Product", "sku": "Item No."}, "header_row": 1, "sheet": null}','2026-12-31T07:36:28+00:00');
CREATE TABLE supplier_retail (
    supplier_id INTEGER PRIMARY KEY REFERENCES supplier(id),
    mapping_json TEXT NOT NULL,
    source_path TEXT NOT NULL,
    target_margin TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "supplier_retail" VALUES(1,'{"currency": "USD", "decimal_separator": ".", "delimiter": null, "encoding": null, "fields": {"retail_price": "Price", "sku": "SKU"}, "header_row": 1, "sheet": null}','C:/shop/retail_prices.csv','0.375','2026-12-31T07:36:28+00:00');
CREATE INDEX snapshot_supplier ON snapshot(supplier_id);
CREATE INDEX issue_snapshot ON issue(snapshot_id);
CREATE TRIGGER snapshot_no_update BEFORE update ON snapshot BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
CREATE TRIGGER snapshot_no_delete BEFORE delete ON snapshot BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
CREATE TRIGGER record_no_update BEFORE update ON record BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
CREATE TRIGGER record_no_delete BEFORE delete ON record BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
CREATE TRIGGER issue_no_update BEFORE update ON issue BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
CREATE TRIGGER issue_no_delete BEFORE delete ON issue BEGIN SELECT RAISE(ABORT, 'catalog snapshots cannot be changed'); END;
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('snapshot',3);
COMMIT;
PRAGMA user_version = 4;
