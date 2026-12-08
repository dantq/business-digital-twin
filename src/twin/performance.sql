-- Physical access paths only; no change to the logical dataset/schema contract.
-- Can be installed on an existing V4 database without rewriting any records.
CREATE INDEX IF NOT EXISTS lot_movement_lot ON inventory.lot_movements(lot_id) INCLUDE(quantity);
