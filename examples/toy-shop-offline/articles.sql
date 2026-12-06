CREATE TABLE articles (topic TEXT PRIMARY KEY, locator TEXT NOT NULL, text TEXT NOT NULL);
INSERT INTO articles VALUES
 ('damaged', 'articles/returns#damaged', 'Send a photo in 14 days. We send a new item for free.'),
 ('cities', 'articles/shipping#cities', 'We ship to Chennai and Pune.'),
 ('time', 'articles/shipping#time', 'Delivery takes 3 to 5 days.');
