DROP TABLE IF EXISTS orders;
CREATE TABLE orders (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  store_id    SMALLINT UNSIGNED NOT NULL,
  status      ENUM('pending', 'paid', 'shipped', 'cancelled') NOT NULL,
  created_at  DATETIME NOT NULL,
  total_cents INT UNSIGNED NOT NULL,
  notes       VARCHAR(120) NOT NULL
) ENGINE = InnoDB;
