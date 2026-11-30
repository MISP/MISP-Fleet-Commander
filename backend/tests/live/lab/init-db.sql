-- One MariaDB, three databases, one user. Runs once, on first init of the db volume
-- (official mariadb image: /docker-entrypoint-initdb.d, executed as root).
CREATE DATABASE IF NOT EXISTS `misp_a`;
CREATE DATABASE IF NOT EXISTS `misp_b`;
CREATE DATABASE IF NOT EXISTS `misp_c`;
CREATE USER IF NOT EXISTS 'misp'@'%' IDENTIFIED BY 'lab-db-pass';
GRANT ALL PRIVILEGES ON `misp_a`.* TO 'misp'@'%';
GRANT ALL PRIVILEGES ON `misp_b`.* TO 'misp'@'%';
GRANT ALL PRIVILEGES ON `misp_c`.* TO 'misp'@'%';
FLUSH PRIVILEGES;
