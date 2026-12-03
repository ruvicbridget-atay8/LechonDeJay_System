CREATE DATABASE IF NOT EXISTS lechondejay_db;
USE lechondejay_db;

-- =========================
-- DISCOUNT TYPES
-- =========================
CREATE TABLE discount_types (
    discount_type_id INT AUTO_INCREMENT PRIMARY KEY,
    discount_name VARCHAR(50) NOT NULL UNIQUE,
    discount_value DECIMAL(10,2) NOT NULL DEFAULT 0.00
);

INSERT INTO discount_types (discount_type_id, discount_name, discount_value)
VALUES
(1, 'Regular', 0.00),
(2, 'VIP', 10.00),
(3, 'Promo', 5.00),
(4, 'Senior Citizen', 20.00),
(5, 'PWD', 20.00);

-- =========================
-- PAYMENT METHODS
-- =========================
CREATE TABLE payment_methods (
    payment_method_id INT AUTO_INCREMENT PRIMARY KEY,
    method_name VARCHAR(30) NOT NULL UNIQUE
);

-- =========================
-- CATEGORIES
-- =========================
CREATE TABLE categories (
    category_id INT AUTO_INCREMENT PRIMARY KEY,
    category_name VARCHAR(50) NOT NULL UNIQUE
);

-- =========================
-- USERS
-- =========================
CREATE TABLE users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(100) NOT NULL,
    username VARCHAR(50) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,

    role ENUM(
        'Admin',
        'Cashier'
    ) NOT NULL,

    contact_number VARCHAR(20),

    account_status ENUM(
        'Active',
        'Deactivated'
    ) DEFAULT 'Active'
);

-- =========================
-- SHIFTS
-- =========================
CREATE TABLE shifts (
    shift_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    shift_date DATE NOT NULL,
    opening_cash DECIMAL(10,2) NOT NULL,
    cash_sales DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    expected_cash DECIMAL(10,2) NOT NULL,
    actual_cash DECIMAL(10,2),
    cash_difference DECIMAL(10,2),

    CONSTRAINT fk_shift_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    UNIQUE (user_id, shift_date)
);

-- =========================
-- PRODUCTS
-- =========================
CREATE TABLE products (
    product_id INT AUTO_INCREMENT PRIMARY KEY,
    sku VARCHAR(30) NOT NULL UNIQUE,
    category_id INT NOT NULL,
    name VARCHAR(100) NOT NULL,
    price DECIMAL(10,2) NOT NULL,

    unit ENUM(
        'piece',
        'kilogram',
        'tray'
    ) NOT NULL,

    current_stock DECIMAL(10,2) NOT NULL DEFAULT 0,
    reorder_level DECIMAL(10,2) NOT NULL DEFAULT 0,

    status ENUM(
        'Available',
        'Unavailable',
        'Archived'
    ) DEFAULT 'Available',

    product_type ENUM(
        'Finished Good',
        'Raw Material'
    ) NOT NULL,

    is_addon BOOLEAN NOT NULL DEFAULT FALSE,
    size VARCHAR(30),
    kilos DECIMAL(6,2),
    serving_pax INT,
    expiry_date DATE,

    CONSTRAINT fk_product_category
        FOREIGN KEY (category_id)
        REFERENCES categories(category_id)
);

UPDATE products
SET is_addon = TRUE
WHERE sku IN ('SNK-003', 'SNK-004', 'DRK-001');

-- =========================
-- TRANSACTIONS
-- =========================
CREATE TABLE transactions (
    transaction_id INT AUTO_INCREMENT PRIMARY KEY,
    order_number VARCHAR(20) NOT NULL UNIQUE,
    date_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    order_type ENUM(
        'Dine-In',
        'Take-Out'
    ) NOT NULL,

    item_name VARCHAR(100),
    amount DECIMAL(10,2) NOT NULL,
    subtotal DECIMAL(10,2) NOT NULL,
    discount_amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    total_due DECIMAL(10,2) NOT NULL,

    -- Net amount (after discount) of item lines voided so far.
    -- Maintained ONLY by the item-line void trigger. The original
    -- subtotal / discount_amount / total_due above never change.
    voided_total DECIMAL(10,2) NOT NULL DEFAULT 0.00,

    status ENUM(
        'Completed',
        'Voided',
        'Refunded'
    ) NOT NULL,

    void_refund_reason VARCHAR(255),
    discount_id_number VARCHAR(30),
    discount_name VARCHAR(100),
    customer_name VARCHAR(100),
    customer_contact VARCHAR(20),
    discount_type_id INT NOT NULL,
    payment_method_id INT NOT NULL,
    processed_by_user_id INT NOT NULL,
    approved_by_user_id INT,

    CONSTRAINT fk_transaction_discount
        FOREIGN KEY (discount_type_id)
        REFERENCES discount_types(discount_type_id),

    CONSTRAINT fk_transaction_payment
        FOREIGN KEY (payment_method_id)
        REFERENCES payment_methods(payment_method_id),

    CONSTRAINT fk_transaction_staff
        FOREIGN KEY (processed_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_transaction_approver
        FOREIGN KEY (approved_by_user_id)
        REFERENCES users(user_id)
);

-- =========================
-- TRANSACTION ITEMS
-- =========================
CREATE TABLE transaction_items (
    transaction_id INT NOT NULL,
    line_no INT NOT NULL,
    product_id INT NOT NULL,
    parent_line_no INT,
    quantity DECIMAL(10,2) NOT NULL,
    voided_quantity DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    unit_price DECIMAL(10,2) NOT NULL,
    line_total DECIMAL(10,2) NOT NULL,
    voided_amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    is_addon BOOLEAN NOT NULL DEFAULT FALSE,

    -- Partial void quantities accumulate; status changes only when fully voided.
    line_status ENUM('Active','Voided') NOT NULL DEFAULT 'Active',
    void_reason VARCHAR(255) NULL,
    voided_by_user_id INT NULL,      -- the approving Admin
    voided_at DATETIME NULL,

    PRIMARY KEY (transaction_id, line_no),

    CONSTRAINT fk_ti_transaction
        FOREIGN KEY (transaction_id)
        REFERENCES transactions(transaction_id),

    CONSTRAINT fk_ti_product
        FOREIGN KEY (product_id)
        REFERENCES products(product_id),

    CONSTRAINT fk_ti_parent
        FOREIGN KEY (transaction_id, parent_line_no)
        REFERENCES transaction_items(transaction_id, line_no),

    CONSTRAINT fk_ti_voided_by
        FOREIGN KEY (voided_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT chk_ti_void CHECK (
        (
            line_status = 'Active'
            AND void_reason IS NULL
            AND voided_by_user_id IS NULL
            AND voided_at IS NULL
        )
        OR
        (
            line_status = 'Voided'
            AND void_reason IS NOT NULL
            AND voided_by_user_id IS NOT NULL
            AND voided_at IS NOT NULL
        )
    ),

    CONSTRAINT chk_ti_voided_quantity CHECK (
        voided_quantity >= 0
        AND voided_quantity <= quantity
        AND (
            (line_status = 'Active' AND voided_quantity < quantity)
            OR (line_status = 'Voided' AND voided_quantity = quantity)
        )
    ),

    CONSTRAINT chk_ti_voided_amount CHECK (
        voided_amount >= 0 AND voided_amount <= line_total
    )
);

-- =========================
-- MANAGES (USER <-> PRODUCT)
-- =========================
CREATE TABLE manages (
    user_id INT NOT NULL,
    product_id INT NOT NULL,
    last_modified DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    action_type ENUM(
        'create',
        'update',
        'archive'
    ) NOT NULL,

    PRIMARY KEY (user_id, product_id),

    CONSTRAINT fk_manage_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_manage_product
        FOREIGN KEY (product_id)
        REFERENCES products(product_id)
);

-- =========================
-- STOCK MOVEMENT
-- =========================
CREATE TABLE stock_movement (
    movement_id INT AUTO_INCREMENT PRIMARY KEY,
    product_id INT NOT NULL,
    user_id INT NOT NULL,

    movement_type ENUM(
        'Stock In',
        'Stock Out',
        'Adjustment'
    ) NOT NULL,

    quantity DECIMAL(10,2) NOT NULL,
    date_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    reason ENUM(
        'Delivery',      -- Stock In
        'Void Reversal', -- Automatic Stock In when a transaction is Voided
        'Sale',          -- Automatic Stock Out for Cashier
        'Spoilage',      -- Manual Stock Out
        'Wastage',       -- Manual Stock Out
        'Damaged',       -- Manual Stock Out
        'Expired',       -- Manual Stock Out
        'Count Correction'
    ) NOT NULL,

    -- Sale and Void Reversal movements point to the sale line; reversals also
    -- retain the approval request that authorized the returned quantity.
    transaction_id INT NULL,
    line_no INT NULL,
    approval_request_id INT NULL,

    -- Delivery only: expiry date of the delivered batch
    expiry_date DATE NULL,

    CONSTRAINT fk_stock_product
        FOREIGN KEY (product_id)
        REFERENCES products(product_id),

    CONSTRAINT fk_stock_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_stock_line
        FOREIGN KEY (transaction_id, line_no)
        REFERENCES transaction_items(transaction_id, line_no),

    CONSTRAINT chk_stock_reason
    CHECK (
        (movement_type = 'Stock In'
            AND reason IN ('Delivery', 'Void Reversal'))

        OR

        (movement_type = 'Stock Out'
            AND reason IN (
                'Sale',
                'Spoilage',
                'Wastage',
                'Damaged',
                'Expired'
            ))

        OR

        (movement_type = 'Adjustment'
            AND reason = 'Count Correction')
    )
);

-- =========================
-- STOCK BATCHES (FIFO)
-- One row per delivery (or opening stock / positive count correction).
-- Sales and stock-outs always take from the OLDEST batch first.
-- Rows are created and changed only by the stock_movement triggers.
-- =========================
CREATE TABLE stock_batches (
    batch_id INT AUTO_INCREMENT PRIMARY KEY,
    product_id INT NOT NULL,
    source_movement_id INT NULL UNIQUE,   -- NULL = opening stock of a new product
    received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    quantity_received DECIMAL(10,2) NOT NULL,
    quantity_remaining DECIMAL(10,2) NOT NULL,
    expiry_date DATE NULL,

    KEY idx_batch_fifo (product_id, quantity_remaining, received_at, batch_id),

    CONSTRAINT fk_batch_product
        FOREIGN KEY (product_id)
        REFERENCES products(product_id),

    CONSTRAINT fk_batch_movement
        FOREIGN KEY (source_movement_id)
        REFERENCES stock_movement(movement_id),

    CONSTRAINT chk_batch_qty CHECK (
        quantity_received > 0
        AND quantity_remaining >= 0
        AND quantity_remaining <= quantity_received
    )
);

-- =========================
-- STOCK BATCH USAGE
-- Which batches each stock-out took from and how much has been restored.
-- =========================
CREATE TABLE stock_batch_usage (
    movement_id INT NOT NULL,
    batch_id INT NOT NULL,
    quantity DECIMAL(10,2) NOT NULL,
    quantity_restored DECIMAL(10,2) NOT NULL DEFAULT 0.00,

    PRIMARY KEY (movement_id, batch_id),

    CONSTRAINT fk_usage_movement
        FOREIGN KEY (movement_id)
        REFERENCES stock_movement(movement_id),

    CONSTRAINT fk_usage_batch
        FOREIGN KEY (batch_id)
        REFERENCES stock_batches(batch_id),

    CONSTRAINT chk_usage_qty CHECK (
        quantity > 0
        AND quantity_restored >= 0
        AND quantity_restored <= quantity
    )
);

-- =========================
-- APPROVAL REQUESTS (Void per order or item line / Refund per order)
-- =========================
CREATE TABLE IF NOT EXISTS approval_requests (
    request_id INT AUTO_INCREMENT PRIMARY KEY,
    transaction_id INT NOT NULL,
    requested_by_user_id INT NOT NULL,
    line_no INT NULL,   -- NULL = whole order; non-NULL = the requested line item
    requested_quantity DECIMAL(10,2) NULL,
    approved_amount DECIMAL(10,2) NULL,
    request_type ENUM('Void','Refund') NOT NULL,
    reason VARCHAR(255) NOT NULL,
    status ENUM('Pending','Approved','Cancelled')
        NOT NULL DEFAULT 'Pending',
    reviewed_by_user_id INT NULL,
    requested_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at DATETIME NULL,

    -- One pending request per item line or whole order. A whole-order Void and
    -- a Refund share the same transaction-level target.
    pending_target VARCHAR(30) GENERATED ALWAYS AS
        (CASE WHEN status = 'Pending'
              THEN CONCAT(transaction_id, '-', COALESCE(line_no, 0))
              ELSE NULL END) STORED,

    UNIQUE KEY uq_pending_target (pending_target),
    KEY idx_approval_status (status, requested_at),

    CONSTRAINT fk_ar_transaction
        FOREIGN KEY (transaction_id)
        REFERENCES transactions(transaction_id),

    CONSTRAINT fk_ar_line
        FOREIGN KEY (transaction_id, line_no)
        REFERENCES transaction_items(transaction_id, line_no),

    CONSTRAINT fk_ar_requester
        FOREIGN KEY (requested_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_ar_reviewer
        FOREIGN KEY (reviewed_by_user_id)
        REFERENCES users(user_id),

    CONSTRAINT chk_ar_target CHECK (
        (request_type = 'Void')
        OR
        (request_type = 'Refund' AND line_no IS NULL)
    ),

    CONSTRAINT chk_ar_review CHECK (
        (
            status = 'Pending'
            AND reviewed_by_user_id IS NULL
            AND reviewed_at IS NULL
        )
        OR
        (
            status <> 'Pending'
            AND reviewed_by_user_id IS NOT NULL
            AND reviewed_at IS NOT NULL
        )
    ),

    CONSTRAINT chk_ar_requested_quantity CHECK (
        requested_quantity IS NULL OR requested_quantity > 0
    ),

    CONSTRAINT chk_ar_approved_amount CHECK (
        approved_amount IS NULL OR approved_amount >= 0
    )
);

ALTER TABLE stock_movement
    ADD UNIQUE KEY uq_stock_void_request_line
        (approval_request_id, transaction_id, line_no),
    ADD CONSTRAINT fk_stock_approval_request
        FOREIGN KEY (approval_request_id)
        REFERENCES approval_requests(request_id);

ALTER TABLE approval_requests
    DROP CHECK chk_ar_target,
    ADD CONSTRAINT chk_ar_target CHECK (
        (request_type = 'Void')
        OR
        (request_type = 'Refund' AND line_no IS NULL)
    );
