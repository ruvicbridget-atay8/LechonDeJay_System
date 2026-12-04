-- =====================================================================
-- LECHON DE JAY POS AND INVENTORY SYSTEM: TRIGGERS
-- Run this AFTER the schema file (SQL Database Design).
-- It can be run again and again: every trigger is dropped before it is created.
--
-- HOW THE BACKEND SHOULD WORK WITH THESE TRIGGERS
--   1. STOCK has ONE owner: the trigger on stock_movement.
--      The backend must NEVER update products.current_stock itself.
--      It only inserts stock_movement rows, and the trigger applies them.
--      (If the backend also deducted stock, every sale would deduct twice.)
--   2. Checkout order: insert the transaction, then its lines in line_no order
--      (the main item first, then its add-ons), then one 'Stock Out' / 'Sale'
--      stock_movement per line. Wrap all of it in ONE database transaction,
--      so a failed trigger (for example, not enough stock) rolls back the sale.
--   3. line_total, cash_sales, expected_cash and cash_difference are computed
--      here. The backend can send any value for them. It will be overwritten.
--
--   4. VOID (whole order or per item line). The cashier can request either
--      scope. The Admin approves or rejects the request. A whole-order approval
--      voids all remaining quantities, while an item approval voids only the
--      requested quantity. A line stays Active until its full quantity is voided.
--      - Add-ons: void the add-on line items first, then their main line item
--        (or void an add-on alone). A main line item cannot be voided while
--        its add-ons are still Active.
--      - The backend records the approved void quantity and amount, then inserts
--        a linked 'Stock In' / 'Void Reversal' movement in the same transaction.
--      - transactions.voided_total is kept by the trigger. The order becomes
--        'Voided' only when every line's full quantity has been voided.
--        Do not set transactions.status = 'Voided' directly.
--      - Refund stays whole-order (status = 'Refunded').
--
--   5. FIFO STOCK (new). Every delivery becomes a batch (stock_batches). Stock-outs
--      take from the oldest batch first, automatically. The backend only inserts
--      stock_movement rows, as before, with these additions:
--        - Delivery: optional expiry_date on the movement (the batch expiry).
--        - Sale: set transaction_id and line_no (one Sale per line, quantity =
--          line quantity).
--        - Void Reversal: set transaction_id, line_no, and approval_request_id.
--          The approved quantity is restored to the original batches in reverse
--          FIFO-consumption order, allowing safe partial restorations.
--      Never write to stock_batches or stock_batch_usage directly.
--
-- Error messages come from SIGNAL SQLSTATE '45000'. The backend can catch
-- them and show the message text.
-- =====================================================================

USE lechondejay_db;

DELIMITER $$

-- =====================================================================
-- SECTION 1: NEVER DELETE (NFR-04, FR-45, FR-67)
-- Transactions, lines, users, products, stock movements and shifts are
-- archived, deactivated or voided. They are never deleted.
-- =====================================================================

DROP TRIGGER IF EXISTS trg_transactions_block_delete$$
-- Blocks deleting a transaction. Voided and refunded sales stay on record.
CREATE TRIGGER trg_transactions_block_delete
BEFORE DELETE ON transactions
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Transactions cannot be deleted. Void or refund them instead.';
END$$

DROP TRIGGER IF EXISTS trg_transaction_items_block_delete$$
-- Blocks deleting a sale line, add-ons included.
CREATE TRIGGER trg_transaction_items_block_delete
BEFORE DELETE ON transaction_items
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Transaction line items cannot be deleted.';
END$$

DROP TRIGGER IF EXISTS trg_users_block_delete$$
-- Blocks deleting an employee account. Deactivate it instead, so old
-- sales, shifts and stock entries keep the staff name.
CREATE TRIGGER trg_users_block_delete
BEFORE DELETE ON users
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Accounts cannot be deleted. Deactivate the account instead.';
END$$

DROP TRIGGER IF EXISTS trg_products_block_delete$$
-- Blocks deleting a product. Archive it instead, so sales history stays intact.
CREATE TRIGGER trg_products_block_delete
BEFORE DELETE ON products
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Products cannot be deleted. Archive the product instead.';
END$$

DROP TRIGGER IF EXISTS trg_stock_movement_block_delete$$
-- Blocks deleting a stock movement. The stock log is an audit trail.
CREATE TRIGGER trg_stock_movement_block_delete
BEFORE DELETE ON stock_movement
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Stock movements cannot be deleted.';
END$$

DROP TRIGGER IF EXISTS trg_shifts_block_delete$$
-- Blocks deleting a shift record.
CREATE TRIGGER trg_shifts_block_delete
BEFORE DELETE ON shifts
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Shift records cannot be deleted.';
END$$


-- =====================================================================
-- SECTION 2: REFERENCE DATA (users, discount types, payment methods)
-- =====================================================================

DROP TRIGGER IF EXISTS trg_users_before_update$$
-- Stops the last active Admin from being deactivated or demoted,
-- so the system can never be left without an Admin.
CREATE TRIGGER trg_users_before_update
BEFORE UPDATE ON users
FOR EACH ROW
BEGIN
    DECLARE v_other_admins INT DEFAULT 0;

    IF OLD.role = 'Admin'
       AND OLD.account_status = 'Active'
       AND (NEW.role <> 'Admin' OR NOT (NEW.account_status <=> 'Active')) THEN

        SELECT COUNT(*) INTO v_other_admins
        FROM users
        WHERE role = 'Admin'
          AND account_status = 'Active'
          AND user_id <> OLD.user_id;

        IF v_other_admins = 0 THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Cannot deactivate or demote the last active Admin.';
        END IF;
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_discount_types_before_insert$$
-- A discount value cannot be negative, and Regular must always be 0 (no reduction).
CREATE TRIGGER trg_discount_types_before_insert
BEFORE INSERT ON discount_types
FOR EACH ROW
BEGIN
    IF NEW.discount_value < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Discount value cannot be negative.';
    END IF;

    IF NEW.discount_name = 'Regular' AND NEW.discount_value <> 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The Regular discount type must have a value of 0.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_discount_types_before_update$$
-- Same rules on edit. Regular also cannot be renamed, because every
-- sale without a discount depends on it.
CREATE TRIGGER trg_discount_types_before_update
BEFORE UPDATE ON discount_types
FOR EACH ROW
BEGIN
    IF NEW.discount_value < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Discount value cannot be negative.';
    END IF;

    IF OLD.discount_name = 'Regular'
       AND (NEW.discount_name <> 'Regular' OR NEW.discount_value <> 0) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The Regular discount type cannot be renamed or given a value.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_discount_types_block_delete$$
-- Regular cannot be deleted. (Other types in use are already protected
-- by the foreign key on transactions.)
CREATE TRIGGER trg_discount_types_block_delete
BEFORE DELETE ON discount_types
FOR EACH ROW
BEGIN
    IF OLD.discount_name = 'Regular' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The Regular discount type cannot be deleted.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_payment_methods_block_update$$
-- Payment methods are fixed labels (Cash, GCash/E-Wallet, Card).
CREATE TRIGGER trg_payment_methods_block_update
BEFORE UPDATE ON payment_methods
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Payment methods are fixed and cannot be edited.';
END$$

DROP TRIGGER IF EXISTS trg_payment_methods_block_delete$$
-- Same reason as above, for delete.
CREATE TRIGGER trg_payment_methods_block_delete
BEFORE DELETE ON payment_methods
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Payment methods are fixed and cannot be deleted.';
END$$


-- =====================================================================
-- SECTION 3: PRODUCTS (FR-21 to FR-30)
-- =====================================================================

DROP TRIGGER IF EXISTS trg_products_before_insert$$
-- Checks a new product:
--   * price, stock and reorder level cannot be negative
--   * size, kilos and serving_pax are required for Whole Lechon only,
--     and must be empty for every other category
--   * the Raw Materials category and the Raw Material product type go together
CREATE TRIGGER trg_products_before_insert
BEFORE INSERT ON products
FOR EACH ROW
BEGIN
    DECLARE v_category VARCHAR(50) DEFAULT NULL;

    IF NEW.price < 0 OR NEW.current_stock < 0 OR NEW.reorder_level < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Price, stock and reorder level cannot be negative.';
    END IF;

    SELECT category_name INTO v_category
    FROM categories
    WHERE category_id = NEW.category_id;

    IF v_category = 'Whole Lechon' THEN
        IF NEW.size IS NULL OR TRIM(NEW.size) = ''
           OR NEW.kilos IS NULL OR NEW.serving_pax IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Whole Lechon needs size, kilos and serving pax.';
        END IF;
    ELSE
        IF NEW.size IS NOT NULL OR NEW.kilos IS NOT NULL OR NEW.serving_pax IS NOT NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Size, kilos and serving pax are only for Whole Lechon.';
        END IF;
    END IF;

    IF (v_category = 'Raw Materials' AND NEW.product_type <> 'Raw Material')
       OR (v_category <> 'Raw Materials' AND NEW.product_type = 'Raw Material') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Raw Materials category and Raw Material type must match.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_products_before_update$$
-- Same checks as on insert, applied when a product is edited.
CREATE TRIGGER trg_products_before_update
BEFORE UPDATE ON products
FOR EACH ROW
BEGIN
    DECLARE v_category VARCHAR(50) DEFAULT NULL;

    IF NEW.price < 0 OR NEW.current_stock < 0 OR NEW.reorder_level < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Price, stock and reorder level cannot be negative.';
    END IF;

    SELECT category_name INTO v_category
    FROM categories
    WHERE category_id = NEW.category_id;

    IF v_category = 'Whole Lechon' THEN
        IF NEW.size IS NULL OR TRIM(NEW.size) = ''
           OR NEW.kilos IS NULL OR NEW.serving_pax IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Whole Lechon needs size, kilos and serving pax.';
        END IF;
    ELSE
        IF NEW.size IS NOT NULL OR NEW.kilos IS NOT NULL OR NEW.serving_pax IS NOT NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Size, kilos and serving pax are only for Whole Lechon.';
        END IF;
    END IF;

    IF (v_category = 'Raw Materials' AND NEW.product_type <> 'Raw Material')
       OR (v_category <> 'Raw Materials' AND NEW.product_type = 'Raw Material') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Raw Materials category and Raw Material type must match.';
    END IF;
END$$


-- =====================================================================
-- SECTION 4: TRANSACTIONS (FR-05 to FR-16, FR-41 to FR-47)
-- =====================================================================

DROP TRIGGER IF EXISTS trg_transactions_before_insert$$
-- Checks a new sale before it is saved:
--   * a new sale always starts as Completed, with no void reason or approver
--   * the staff member who processed it must have an Active account
--   * subtotal, discount and total add up: total_due = subtotal - discount_amount
--   * Senior Citizen and PWD sales must have the discount ID number and name (FR-08)
--   * Cash: the amount tendered must cover the total due
--   * GCash/E-Wallet and Card: the amount equals the total due (A-16)
-- Note: the column "amount" is the amount tendered.
CREATE TRIGGER trg_transactions_before_insert
BEFORE INSERT ON transactions
FOR EACH ROW
BEGIN
    DECLARE v_user_status   VARCHAR(20) DEFAULT NULL;
    DECLARE v_discount_type VARCHAR(50) DEFAULT NULL;
    DECLARE v_method        VARCHAR(30) DEFAULT NULL;

    IF NEW.status <> 'Completed' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A new transaction must start as Completed.';
    END IF;

    IF NEW.void_refund_reason IS NOT NULL OR NEW.approved_by_user_id IS NOT NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A new transaction cannot have a void reason or approver.';
    END IF;

    SELECT account_status INTO v_user_status
    FROM users
    WHERE user_id = NEW.processed_by_user_id;

    IF v_user_status IS NULL OR v_user_status <> 'Active' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The staff member must have an Active account.';
    END IF;

    IF NEW.subtotal < 0
       OR NEW.discount_amount < 0
       OR NEW.discount_amount > NEW.subtotal THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Invalid subtotal or discount amount.';
    END IF;

    IF NEW.total_due <> NEW.subtotal - NEW.discount_amount THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Total due must equal subtotal minus discount.';
    END IF;

    SELECT discount_name INTO v_discount_type
    FROM discount_types
    WHERE discount_type_id = NEW.discount_type_id;

    IF v_discount_type IN ('Senior Citizen', 'PWD') THEN
        IF NEW.discount_id_number IS NULL OR TRIM(NEW.discount_id_number) = ''
           OR NEW.discount_name IS NULL OR TRIM(NEW.discount_name) = '' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Senior and PWD discounts need the ID number and ID name.';
        END IF;
    END IF;

    SELECT method_name INTO v_method
    FROM payment_methods
    WHERE payment_method_id = NEW.payment_method_id;

    IF v_method = 'Cash' THEN
        IF NEW.amount < NEW.total_due THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Amount tendered is less than the total due.';
        END IF;
    ELSEIF v_method IS NOT NULL THEN
        IF NEW.amount <> NEW.total_due THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'For GCash/E-Wallet and Card, amount must equal total due.';
        END IF;
    END IF;

    SET NEW.voided_total = 0.00;
END$$

DROP TRIGGER IF EXISTS trg_transactions_before_update$$
-- Protects a saved sale (FR-45, FR-46):
--   * a Voided or Refunded sale is locked and can never change again
--   * the money, order, payment and staff fields of a sale can never change
--   * voided_total only changes through the item-line void trigger
--   * a Completed sale can only be changed to Voided or Refunded, and that needs
--     a reason and an approving Admin who has an Active account
--   * Voided is reached only by voiding every item line (done by the line trigger)
--   * while a sale stays Completed, only the customer and discount ID details
--     can be edited
CREATE TRIGGER trg_transactions_before_update
BEFORE UPDATE ON transactions
FOR EACH ROW
BEGIN
    DECLARE v_approver_role   VARCHAR(20) DEFAULT NULL;
    DECLARE v_approver_status VARCHAR(20) DEFAULT NULL;

    IF OLD.status <> 'Completed' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Voided and refunded transactions are locked.';
    END IF;

    IF NEW.transaction_id <> OLD.transaction_id
       OR NEW.order_number <> OLD.order_number
       OR NEW.date_time <> OLD.date_time
       OR NEW.order_type <> OLD.order_type
       OR NEW.amount <> OLD.amount
       OR NEW.subtotal <> OLD.subtotal
       OR NEW.discount_amount <> OLD.discount_amount
       OR NEW.total_due <> OLD.total_due
       OR NEW.discount_type_id <> OLD.discount_type_id
       OR NEW.payment_method_id <> OLD.payment_method_id
       OR NEW.processed_by_user_id <> OLD.processed_by_user_id THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Order, money, payment and staff fields cannot be changed.';
    END IF;

    IF NOT (NEW.voided_total <=> OLD.voided_total) THEN
        IF COALESCE(@lc_line_void, 0) <> 1 THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'The voided amount is set automatically when a line item is voided.';
        END IF;

        IF NEW.voided_total < OLD.voided_total OR NEW.voided_total > NEW.total_due THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Invalid voided amount.';
        END IF;
    END IF;

    IF NEW.status = 'Completed' THEN
        IF NOT (NEW.void_refund_reason <=> OLD.void_refund_reason)
           OR NOT (NEW.approved_by_user_id <=> OLD.approved_by_user_id) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Reason and approver are only set when voiding or refunding.';
        END IF;
    ELSE
        -- NEW.status is Voided or Refunded
        IF NEW.status = 'Voided' AND COALESCE(@lc_line_void, 0) <> 1 THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Whole-order voids must be processed through an approved void request.';
        END IF;

        IF NEW.void_refund_reason IS NULL OR TRIM(NEW.void_refund_reason) = '' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'A reason is required to void or refund.';
        END IF;

        IF NEW.approved_by_user_id IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'An approving Admin is required to void or refund.';
        END IF;

        SELECT role, account_status INTO v_approver_role, v_approver_status
        FROM users
        WHERE user_id = NEW.approved_by_user_id;

        IF v_approver_role IS NULL
           OR v_approver_role <> 'Admin'
           OR v_approver_status <> 'Active' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'The approver must be an Active Admin.';
        END IF;
    END IF;
END$$


-- =====================================================================
-- SECTION 5: TRANSACTION ITEMS (FR-03, FR-16, FR-17) + VOID PER ITEM LINE
-- =====================================================================

DROP TRIGGER IF EXISTS trg_transaction_items_before_insert$$
-- Checks a new sale line and calculates its total:
--   * lines can only be added to a Completed transaction
--   * quantity must be above 0 and unit price cannot be negative
--   * only Available finished goods can be sold (not raw materials,
--     not Unavailable or Archived items)
--   * an add-on must point to a main line in the same sale, and a main line
--     must not have a parent
--   * a new line always starts Active (no void details)
--   * line_total is always quantity x unit_price (anything sent is overwritten)
CREATE TRIGGER trg_transaction_items_before_insert
BEFORE INSERT ON transaction_items
FOR EACH ROW
BEGIN
    DECLARE v_txn_status    VARCHAR(20) DEFAULT NULL;
    DECLARE v_product_type  VARCHAR(20) DEFAULT NULL;
    DECLARE v_product_state VARCHAR(20) DEFAULT NULL;
    DECLARE v_parent_addon  BOOLEAN     DEFAULT NULL;

    SELECT status INTO v_txn_status
    FROM transactions
    WHERE transaction_id = NEW.transaction_id;

    IF v_txn_status IS NULL OR v_txn_status <> 'Completed' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Line items can only be added to a Completed transaction.';
    END IF;

    IF NEW.quantity <= 0 OR NEW.unit_price < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Quantity must be above 0 and unit price cannot be negative.';
    END IF;

    SELECT product_type, status INTO v_product_type, v_product_state
    FROM products
    WHERE product_id = NEW.product_id;

    IF v_product_type IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Product not found.';
    END IF;

    IF v_product_type <> 'Finished Good' OR v_product_state <> 'Available' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Only Available finished goods can be sold.';
    END IF;

    IF NEW.is_addon THEN
        IF NEW.parent_line_no IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'An add-on line item needs a parent line item.';
        END IF;

        SELECT is_addon INTO v_parent_addon
        FROM transaction_items
        WHERE transaction_id = NEW.transaction_id
          AND line_no = NEW.parent_line_no;

        IF v_parent_addon IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Parent line item not found. Insert the main line item first.';
        END IF;

        IF v_parent_addon THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'An add-on cannot be the parent of another add-on.';
        END IF;
    ELSE
        IF NEW.parent_line_no IS NOT NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Only add-on line items can have a parent line item.';
        END IF;
    END IF;

    IF NEW.line_status <> 'Active'
       OR NEW.void_reason IS NOT NULL
       OR NEW.voided_by_user_id IS NOT NULL
       OR NEW.voided_at IS NOT NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'A new line item must start as Active, with no void details.';
    END IF;

    SET NEW.line_total = ROUND(NEW.quantity * NEW.unit_price, 2);
END$$

DROP TRIGGER IF EXISTS trg_transaction_items_before_update$$
-- Only an approved void may increase the cumulative void quantity and amount.
-- A line stays Active until its entire original quantity has been voided.
CREATE TRIGGER trg_transaction_items_before_update
BEFORE UPDATE ON transaction_items
FOR EACH ROW
BEGIN
    DECLARE v_txn_status      VARCHAR(20) DEFAULT NULL;
    DECLARE v_approver_role   VARCHAR(20) DEFAULT NULL;
    DECLARE v_approver_status VARCHAR(20) DEFAULT NULL;
    DECLARE v_active_addons   INT DEFAULT 0;

    IF NEW.transaction_id <> OLD.transaction_id
       OR NEW.line_no <> OLD.line_no
       OR NEW.product_id <> OLD.product_id
       OR NOT (NEW.parent_line_no <=> OLD.parent_line_no)
       OR NEW.quantity <> OLD.quantity
       OR NEW.unit_price <> OLD.unit_price
       OR NEW.line_total <> OLD.line_total
       OR NEW.is_addon <> OLD.is_addon THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Transaction line items cannot be edited after they are saved. They can only be voided.';
    END IF;

    IF COALESCE(@lc_migration_backfill, 0) = 1 THEN
        IF NOT (NEW.line_status <=> OLD.line_status)
           OR NOT (NEW.void_reason <=> OLD.void_reason)
           OR NOT (NEW.voided_by_user_id <=> OLD.voided_by_user_id)
           OR NOT (NEW.voided_at <=> OLD.voided_at)
           OR NEW.voided_quantity < 0
           OR NEW.voided_quantity > NEW.quantity
           OR NEW.voided_amount < 0
           OR NEW.voided_amount > NEW.line_total
           OR (NEW.line_status = 'Voided'
               AND NEW.voided_quantity <> NEW.quantity)
           OR (NEW.line_status = 'Active'
               AND NEW.voided_quantity >= NEW.quantity) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Invalid historical void data backfill.';
        END IF;
    ELSE
        IF OLD.line_status <> 'Active' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'This line item is already voided and locked.';
        END IF;

        IF COALESCE(@lc_line_void, 0) <> 1
           OR NEW.voided_quantity <= OLD.voided_quantity
           OR NEW.voided_quantity > NEW.quantity
           OR NEW.voided_amount < OLD.voided_amount
           OR NEW.voided_amount > NEW.line_total
           OR NOT (NEW.voided_amount - OLD.voided_amount <=> @lc_void_amount) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Line-item void quantities and amounts are set only by an approved request.';
        END IF;

        IF (NEW.line_status = 'Voided' AND NEW.voided_quantity <> NEW.quantity)
           OR (NEW.line_status = 'Active' AND NEW.voided_quantity >= NEW.quantity) THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'A line is marked Voided only after its full quantity is voided.';
        END IF;

        IF NEW.line_status = 'Active' THEN
            IF NEW.void_reason IS NOT NULL
               OR NEW.voided_by_user_id IS NOT NULL
               OR NEW.voided_at IS NOT NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Partial void details are recorded in the approval request.';
            END IF;
        ELSEIF NEW.line_status <> 'Voided' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Invalid transaction line status.';
        END IF;

        SELECT status INTO v_txn_status
        FROM transactions
        WHERE transaction_id = OLD.transaction_id;

        IF v_txn_status IS NULL OR v_txn_status <> 'Completed' THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Line items can only be voided on a Completed transaction.';
        END IF;

        IF NEW.line_status = 'Voided' THEN
            IF NEW.void_reason IS NULL OR TRIM(NEW.void_reason) = '' THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'A reason is required to void a line item.';
            END IF;

            IF NEW.voided_by_user_id IS NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'An approving Admin is required to void a line item.';
            END IF;

            SELECT role, account_status INTO v_approver_role, v_approver_status
            FROM users
            WHERE user_id = NEW.voided_by_user_id;

            IF v_approver_role IS NULL
               OR v_approver_role <> 'Admin'
               OR v_approver_status <> 'Active' THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'The approver must be an Active Admin.';
            END IF;
        ELSE
            IF NEW.void_reason IS NOT NULL
               OR NEW.voided_by_user_id IS NOT NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Partial void details are recorded in the approval request.';
            END IF;
        END IF;

        SELECT COUNT(*) INTO v_active_addons
        FROM transaction_items
        WHERE transaction_id = OLD.transaction_id
          AND parent_line_no = OLD.line_no
          AND line_status = 'Active';

        IF v_active_addons > 0 THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Void the add-on line items first, then the main line item.';
        END IF;

        SET NEW.voided_at = IF(NEW.line_status = 'Voided', NOW(), NULL);
    END IF;

    IF COALESCE(@lc_migration_backfill, 0) <> 1
       AND NEW.line_status <> 'Active'
       AND NEW.line_status <> 'Voided' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Invalid transaction line status.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_transaction_items_after_update$$
-- Adds the approved amount to the transaction. The transaction becomes
-- Voided only after every line has had its full quantity voided.
CREATE TRIGGER trg_transaction_items_after_update
AFTER UPDATE ON transaction_items
FOR EACH ROW
BEGIN
    DECLARE v_active_left INT DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET @lc_line_void = 0;
        RESIGNAL;
    END;

    IF COALESCE(@lc_migration_backfill, 0) <> 1
       AND NEW.voided_quantity > OLD.voided_quantity THEN
        SELECT COUNT(*) INTO v_active_left
        FROM transaction_items
        WHERE transaction_id = NEW.transaction_id
          AND line_status = 'Active';

        SET @lc_line_void = 1;

        IF v_active_left = 0 THEN
            UPDATE transactions
            SET voided_total       = total_due,
                status             = 'Voided',
                void_refund_reason = LEFT(CONCAT('All item lines voided. Last reason: ', NEW.void_reason), 255),
                approved_by_user_id = NEW.voided_by_user_id
            WHERE transaction_id = NEW.transaction_id;
        ELSE
            UPDATE transactions
            SET voided_total = LEAST(total_due, voided_total + @lc_void_amount)
            WHERE transaction_id = NEW.transaction_id;
        END IF;

        SET @lc_line_void = 0;
    END IF;
END$$


-- =====================================================================
-- SECTION 6: STOCK MOVEMENTS (FR-18, FR-19, FR-31 to FR-35) + FIFO BATCHES
-- This is the only place that changes products.current_stock.
-- =====================================================================

DROP TRIGGER IF EXISTS trg_stock_movement_before_insert$$
-- Checks a stock movement before it is saved:
--   * the staff member must have an Active account
--   * Stock In and Stock Out need a quantity above 0
--   * Adjustment is a signed amount: positive adds stock, negative removes it,
--     and it cannot be 0
--   * stock can never go below 0 (a sale or stock out with not enough stock
--     is rejected)
-- The movement_type and reason pairs are already checked by the table's CHECK.
CREATE TRIGGER trg_stock_movement_before_insert
BEFORE INSERT ON stock_movement
FOR EACH ROW
BEGIN
    DECLARE v_stock        DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_user_status  VARCHAR(20)   DEFAULT NULL;
    DECLARE v_line_product INT           DEFAULT NULL;
    DECLARE v_line_qty     DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_line_voided  DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_line_status  VARCHAR(20)   DEFAULT NULL;
    DECLARE v_count        INT           DEFAULT 0;
    DECLARE v_already_restored DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_already_reversed DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_request_type VARCHAR(20) DEFAULT NULL;
    DECLARE v_request_status VARCHAR(20) DEFAULT NULL;
    DECLARE v_request_line INT DEFAULT NULL;
    DECLARE v_request_quantity DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_sale_movement INT DEFAULT NULL;

    SELECT account_status INTO v_user_status
    FROM users
    WHERE user_id = NEW.user_id;

    IF v_user_status IS NULL OR v_user_status <> 'Active' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The staff member must have an Active account.';
    END IF;

    SELECT current_stock INTO v_stock
    FROM products
    WHERE product_id = NEW.product_id;

    IF v_stock IS NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Product not found.';
    END IF;

    IF NEW.movement_type IN ('Stock In', 'Stock Out') AND NEW.quantity <= 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Quantity must be above 0.';
    END IF;

    IF NEW.movement_type = 'Adjustment' AND NEW.quantity = 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'An adjustment cannot be 0.';
    END IF;

    IF NEW.movement_type = 'Stock Out' AND v_stock - NEW.quantity < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Not enough stock for this movement.';
    END IF;

    IF NEW.movement_type = 'Adjustment' AND v_stock + NEW.quantity < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This adjustment would make stock negative.';
    END IF;

    -- FIFO links: Sale and Void Reversal belong to a transaction line
    IF NEW.reason IN ('Sale', 'Void Reversal') THEN
        IF NEW.transaction_id IS NULL OR NEW.line_no IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Sale and Void Reversal movements must name the transaction and line item.';
        END IF;

        SELECT product_id, quantity, voided_quantity, line_status
          INTO v_line_product, v_line_qty, v_line_voided, v_line_status
        FROM transaction_items
        WHERE transaction_id = NEW.transaction_id
          AND line_no = NEW.line_no;

        IF v_line_product IS NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Transaction line item not found.';
        END IF;

        IF v_line_product <> NEW.product_id THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'The product does not match the transaction line item.';
        END IF;

        IF NEW.reason = 'Sale' THEN
            IF NEW.approval_request_id IS NOT NULL
               OR NEW.quantity <> v_line_qty
               OR v_line_status <> 'Active'
               OR v_line_voided <> 0 THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Cannot record a sale for a voided line item.';
            END IF;

            SELECT COUNT(*) INTO v_count
            FROM stock_movement
            WHERE transaction_id = NEW.transaction_id
              AND line_no = NEW.line_no
              AND reason = 'Sale';

            IF v_count > 0 THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'This line item already has a movement of this kind.';
            END IF;
        ELSE
            IF NEW.approval_request_id IS NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'A void reversal must reference its approved request.';
            END IF;

            SELECT request_type, status, line_no, requested_quantity
              INTO v_request_type, v_request_status, v_request_line,
                   v_request_quantity
            FROM approval_requests
            WHERE request_id = NEW.approval_request_id
              AND transaction_id = NEW.transaction_id;

            IF v_request_type IS NULL
               OR v_request_type <> 'Void'
               OR v_request_status <> 'Pending'
               OR (v_request_line IS NOT NULL AND v_request_line <> NEW.line_no)
               OR (v_request_line IS NOT NULL
                   AND v_request_quantity <> NEW.quantity) THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Void reversal must match a pending void approval.';
            END IF;

            SELECT movement_id INTO v_sale_movement
            FROM stock_movement
            WHERE transaction_id = NEW.transaction_id
              AND line_no = NEW.line_no
              AND reason = 'Sale'
            LIMIT 1;

            IF v_sale_movement IS NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'No sale movement found for this line item.';
            END IF;

            SELECT COALESCE(SUM(quantity_restored), 0)
              INTO v_already_restored
            FROM stock_batch_usage
            WHERE movement_id = v_sale_movement;

            SELECT COALESCE(SUM(quantity), 0)
              INTO v_already_reversed
            FROM stock_movement
            WHERE transaction_id = NEW.transaction_id
              AND line_no = NEW.line_no
              AND reason = 'Void Reversal';

            IF NEW.quantity <> v_line_voided - v_already_reversed
               OR NEW.quantity > v_line_qty - v_already_restored THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Void reversal quantity exceeds the approved unreturned quantity.';
            END IF;
        END IF;
    ELSE
        IF NEW.transaction_id IS NOT NULL
           OR NEW.line_no IS NOT NULL
           OR NEW.approval_request_id IS NOT NULL THEN
            SIGNAL SQLSTATE '45000'
                SET MESSAGE_TEXT = 'Only Sale and Void Reversal movements link to a transaction line item.';
        END IF;
    END IF;

    IF NEW.expiry_date IS NOT NULL
       AND NOT (NEW.movement_type = 'Stock In' AND NEW.reason = 'Delivery') THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'An expiry date is only for deliveries.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_movement_after_insert$$
-- Applies the movement to the product's current stock AND to its FIFO batches:
--   Stock In / Delivery    = adds stock, opens a new batch (with the expiry date)
--   Stock In / Void Reversal = adds stock, puts the quantity back into the same
--                            batches the sale took it from
--   Stock Out              = subtracts stock, taking from the OLDEST batch first
--                            (sales, spoilage, wastage, damaged, expired)
--   Adjustment             = positive: opens a new batch (no expiry)
--                            negative: takes from the oldest batch first
-- products.current_stock always equals the total of the batches' remaining stock.
CREATE TRIGGER trg_stock_movement_after_insert
AFTER INSERT ON stock_movement
FOR EACH ROW
BEGIN
    DECLARE v_left       DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_take       DECIMAL(10,2) DEFAULT 0.00;
    DECLARE v_remaining  DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_use_qty    DECIMAL(10,2) DEFAULT NULL;
    DECLARE v_batch_id   INT DEFAULT NULL;
    DECLARE v_sale_mv    INT DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET @lc_stock_op = 0;
        RESIGNAL;
    END;

    UPDATE products
    SET current_stock = CASE NEW.movement_type
                            WHEN 'Stock Out' THEN current_stock - NEW.quantity
                            ELSE current_stock + NEW.quantity
                        END
    WHERE product_id = NEW.product_id;

    SET @lc_stock_op = 1;

    IF (NEW.movement_type = 'Stock In' AND NEW.reason = 'Delivery')
       OR (NEW.movement_type = 'Adjustment' AND NEW.quantity > 0) THEN

        INSERT INTO stock_batches
            (product_id, source_movement_id, received_at,
             quantity_received, quantity_remaining, expiry_date)
        VALUES
            (NEW.product_id, NEW.movement_id, NEW.date_time,
             NEW.quantity, NEW.quantity, NEW.expiry_date);

    ELSEIF NEW.movement_type = 'Stock In' AND NEW.reason = 'Void Reversal' THEN

        SELECT movement_id INTO v_sale_mv
        FROM stock_movement
        WHERE transaction_id = NEW.transaction_id
          AND line_no = NEW.line_no
          AND reason = 'Sale'
        LIMIT 1;

        SET v_left = NEW.quantity;

        restore_loop: LOOP
            SET v_batch_id = NULL;

            SELECT sbu.batch_id,
                   sbu.quantity - sbu.quantity_restored
              INTO v_batch_id, v_use_qty
            FROM stock_batch_usage sbu
            JOIN stock_batches sb ON sb.batch_id = sbu.batch_id
            WHERE sbu.movement_id = v_sale_mv
              AND sbu.quantity_restored < sbu.quantity
            ORDER BY sb.received_at DESC, sb.batch_id DESC
            LIMIT 1;

            IF v_batch_id IS NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'No unreturned batch usage remains for this void quantity.';
            END IF;

            SET v_take = LEAST(v_left, v_use_qty);

            UPDATE stock_batches
            SET quantity_remaining = quantity_remaining + v_take
            WHERE batch_id = v_batch_id;

            UPDATE stock_batch_usage
            SET quantity_restored = quantity_restored + v_take
            WHERE movement_id = v_sale_mv
              AND batch_id = v_batch_id;

            SET v_left = v_left - v_take;
            IF v_left <= 0 THEN
                LEAVE restore_loop;
            END IF;
        END LOOP;

    ELSE
        -- Stock Out, or a negative Adjustment: take from the oldest batch first
        SET v_left = ABS(NEW.quantity);

        consume_loop: LOOP
            IF v_left <= 0 THEN
                LEAVE consume_loop;
            END IF;

            SET v_batch_id = NULL;

            SELECT batch_id, quantity_remaining INTO v_batch_id, v_remaining
            FROM stock_batches
            WHERE product_id = NEW.product_id
              AND quantity_remaining > 0
            ORDER BY received_at, batch_id
            LIMIT 1;

            IF v_batch_id IS NULL THEN
                SIGNAL SQLSTATE '45000'
                    SET MESSAGE_TEXT = 'Batch records do not match the stock on hand.';
            END IF;

            SET v_take = LEAST(v_left, v_remaining);

            UPDATE stock_batches
            SET quantity_remaining = quantity_remaining - v_take
            WHERE batch_id = v_batch_id;

            INSERT INTO stock_batch_usage (movement_id, batch_id, quantity)
            VALUES (NEW.movement_id, v_batch_id, v_take);

            SET v_left = v_left - v_take;
        END LOOP;
    END IF;

    SET @lc_stock_op = 0;
END$$

DROP TRIGGER IF EXISTS trg_stock_movement_block_update$$
-- The stock log is an audit trail. Fix mistakes with a new Adjustment,
-- never by editing an old entry.
CREATE TRIGGER trg_stock_movement_block_update
BEFORE UPDATE ON stock_movement
FOR EACH ROW
BEGIN
    IF COALESCE(@lc_migration_backfill, 0) <> 1
       OR NEW.movement_id <> OLD.movement_id
       OR NEW.product_id <> OLD.product_id
       OR NEW.user_id <> OLD.user_id
       OR NEW.movement_type <> OLD.movement_type
       OR NEW.quantity <> OLD.quantity
       OR NEW.date_time <> OLD.date_time
       OR NEW.reason <> OLD.reason
       OR NOT (NEW.transaction_id <=> OLD.transaction_id)
       OR NOT (NEW.line_no <=> OLD.line_no)
       OR NOT (NEW.expiry_date <=> OLD.expiry_date) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Stock movements cannot be edited. Add an Adjustment instead.';
    END IF;
END$$


DROP TRIGGER IF EXISTS trg_products_after_insert$$
-- A product created with stock already on hand gets an opening batch,
-- so its stock can be sold first-in-first-out like any delivery.
CREATE TRIGGER trg_products_after_insert
AFTER INSERT ON products
FOR EACH ROW
BEGIN
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET @lc_stock_op = 0;
        RESIGNAL;
    END;

    IF NEW.current_stock > 0 THEN
        SET @lc_stock_op = 1;

        INSERT INTO stock_batches
            (product_id, source_movement_id, received_at,
             quantity_received, quantity_remaining, expiry_date)
        VALUES
            (NEW.product_id, NULL, NOW(),
             NEW.current_stock, NEW.current_stock, NEW.expiry_date);

        SET @lc_stock_op = 0;
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_batches_before_insert$$
-- Batches are created only by the stock movement triggers.
CREATE TRIGGER trg_stock_batches_before_insert
BEFORE INSERT ON stock_batches
FOR EACH ROW
BEGIN
    IF COALESCE(@lc_stock_op, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Stock batches are created automatically by stock movements.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_batches_before_update$$
-- Only the remaining quantity of a batch can change, and only through
-- the stock movement triggers.
CREATE TRIGGER trg_stock_batches_before_update
BEFORE UPDATE ON stock_batches
FOR EACH ROW
BEGIN
    IF COALESCE(@lc_stock_op, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Stock batches are changed automatically by stock movements.';
    END IF;

    IF NEW.batch_id <> OLD.batch_id
       OR NEW.product_id <> OLD.product_id
       OR NOT (NEW.source_movement_id <=> OLD.source_movement_id)
       OR NEW.received_at <> OLD.received_at
       OR NEW.quantity_received <> OLD.quantity_received
       OR NOT (NEW.expiry_date <=> OLD.expiry_date) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Only the remaining quantity of a batch can change.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_batches_block_delete$$
-- Batches are never deleted. An empty batch just stays at 0 remaining.
CREATE TRIGGER trg_stock_batches_block_delete
BEFORE DELETE ON stock_batches
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Stock batches cannot be deleted.';
END$$

DROP TRIGGER IF EXISTS trg_stock_batch_usage_before_insert$$
-- Usage rows are written only by the stock movement trigger.
CREATE TRIGGER trg_stock_batch_usage_before_insert
BEFORE INSERT ON stock_batch_usage
FOR EACH ROW
BEGIN
    IF COALESCE(@lc_stock_op, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Batch usage is recorded automatically by stock movements.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_batch_usage_block_update$$
CREATE TRIGGER trg_stock_batch_usage_block_update
BEFORE UPDATE ON stock_batch_usage
FOR EACH ROW
BEGIN
    IF (COALESCE(@lc_migration_backfill, 0) <> 1
        AND COALESCE(@lc_stock_op, 0) <> 1)
       OR NEW.movement_id <> OLD.movement_id
       OR NEW.batch_id <> OLD.batch_id
       OR NEW.quantity <> OLD.quantity
       OR NEW.quantity_restored < OLD.quantity_restored
       OR NEW.quantity_restored > NEW.quantity
       OR (COALESCE(@lc_migration_backfill, 0) <> 1
           AND NEW.quantity_restored <= OLD.quantity_restored) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Batch usage may only record a valid stock restoration.';
    END IF;
END$$

DROP TRIGGER IF EXISTS trg_stock_batch_usage_block_delete$$
CREATE TRIGGER trg_stock_batch_usage_block_delete
BEFORE DELETE ON stock_batch_usage
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Batch usage records cannot be deleted.';
END$$


-- =====================================================================
-- SECTION 7: SHIFTS AND CASH DRAWER (FR-56 to FR-61)
-- =====================================================================

DROP TRIGGER IF EXISTS trg_shifts_before_insert$$
-- Opening a shift:
--   * the cashier must have an Active account
--   * opening cash cannot be negative
--   * a new shift starts with cash_sales = 0, expected_cash = opening_cash,
--     and no actual cash or difference yet
-- (One shift per user per day is already enforced by the UNIQUE key.)
CREATE TRIGGER trg_shifts_before_insert
BEFORE INSERT ON shifts
FOR EACH ROW
BEGIN
    DECLARE v_user_status VARCHAR(20) DEFAULT NULL;

    SELECT account_status INTO v_user_status
    FROM users
    WHERE user_id = NEW.user_id;

    IF v_user_status IS NULL OR v_user_status <> 'Active' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'The staff member must have an Active account.';
    END IF;

    IF NEW.opening_cash < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Opening cash cannot be negative.';
    END IF;

    SET NEW.cash_sales      = 0.00;
    SET NEW.expected_cash   = NEW.opening_cash;
    SET NEW.actual_cash     = NULL;
    SET NEW.cash_difference = NULL;
END$$

DROP TRIGGER IF EXISTS trg_shifts_before_update$$
-- Closing a shift. The only allowed update is entering the actual cash counted.
--   * a closed shift is locked
--   * user, date and opening cash can never change
--   * cash_sales = total of this cashier's Completed Cash sales on the shift date
--     (voided and refunded sales are left out, and the amount of any voided
--     item lines is taken off the sales that stay Completed)
--   * expected_cash = opening_cash + cash_sales
--   * cash_difference = actual_cash - expected_cash
--     (positive = overage, negative = shortage)
CREATE TRIGGER trg_shifts_before_update
BEFORE UPDATE ON shifts
FOR EACH ROW
BEGIN
    DECLARE v_cash_sales DECIMAL(10,2) DEFAULT 0.00;

    IF OLD.actual_cash IS NOT NULL THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'This shift is already closed.';
    END IF;

    IF NEW.user_id <> OLD.user_id
       OR NEW.shift_date <> OLD.shift_date
       OR NEW.opening_cash <> OLD.opening_cash THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Shift user, date and opening cash cannot be changed.';
    END IF;

    IF NEW.actual_cash IS NULL OR NEW.actual_cash < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Enter the actual cash counted (0 or more) to close the shift.';
    END IF;

    SELECT COALESCE(SUM(t.total_due - t.voided_total), 0.00) INTO v_cash_sales
    FROM transactions t
    JOIN payment_methods pm ON pm.payment_method_id = t.payment_method_id
    WHERE t.processed_by_user_id = OLD.user_id
      AND t.status = 'Completed'
      AND pm.method_name = 'Cash'
      AND t.date_time >= DATE_SUB(OLD.shift_date, INTERVAL 8 HOUR)
      AND t.date_time <  DATE_ADD(OLD.shift_date, INTERVAL 16 HOUR);

    SET NEW.cash_sales      = v_cash_sales;
    SET NEW.expected_cash   = OLD.opening_cash + v_cash_sales;
    SET NEW.cash_difference = NEW.actual_cash - NEW.expected_cash;
END$$

DELIMITER ;

-- =====================================================================
-- OPTIONAL ONE-TIME BACKFILL (only for a database that already had stock
-- before batches existed). A fresh database does not need this.
-- Gives every product with stock on hand one opening batch.
-- =====================================================================
-- SET @lc_stock_op = 1;
-- INSERT INTO stock_batches (product_id, source_movement_id, received_at,
--                            quantity_received, quantity_remaining, expiry_date)
-- SELECT product_id, NULL, NOW(), current_stock, current_stock, expiry_date
-- FROM products
-- WHERE current_stock > 0
--   AND product_id NOT IN (SELECT product_id FROM stock_batches);
-- SET @lc_stock_op = 0;
