-- The app runs this file by itself the first time it connects.
CREATE TABLE IF NOT EXISTS students (
  snuid VARCHAR(5) PRIMARY KEY,
  name VARCHAR(50) NOT NULL,
  rollno BIGINT UNIQUE,
  contact VARCHAR(15) UNIQUE,
  emailid VARCHAR(100) UNIQUE,
  gender CHAR(1),
  year INT,
  major VARCHAR(50),
  password_hash VARCHAR(255) NOT NULL,
  email_verified BOOLEAN NOT NULL DEFAULT FALSE,
  INDEX idx_students_filters (year, major, gender)
);
CREATE TABLE IF NOT EXISTS courses (
  course VARCHAR(20) PRIMARY KEY,
  course_name VARCHAR(100)
);
CREATE TABLE IF NOT EXISTS topics (
  topic_id INT AUTO_INCREMENT PRIMARY KEY,
  topic_name VARCHAR(50) NOT NULL,
  course VARCHAR(20),
  UNIQUE (topic_name, course),
  FOREIGN KEY (course) REFERENCES courses(course) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS topic_strengths (
  student_id VARCHAR(5),
  topic_id INT,
  PRIMARY KEY (student_id, topic_id),
  INDEX idx_topic_strengths (topic_id, student_id),
  FOREIGN KEY (student_id) REFERENCES students(snuid) ON DELETE CASCADE,
  FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS course_strengths (
  student_id VARCHAR(5),
  course VARCHAR(20),
  PRIMARY KEY (student_id, course),
  INDEX idx_course_strengths (course, student_id),
  FOREIGN KEY (student_id) REFERENCES students(snuid) ON DELETE CASCADE,
  FOREIGN KEY (course) REFERENCES courses(course) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS matchrequests (
  request_id INT AUTO_INCREMENT PRIMARY KEY,
  sender_id VARCHAR(5),
  receiver_id VARCHAR(5),
  status ENUM('pending','accepted','rejected','unmatched') DEFAULT 'pending',
  requested_on DATETIME DEFAULT CURRENT_TIMESTAMP,
  responded_on DATETIME NULL,
  UNIQUE (sender_id, receiver_id),
  INDEX idx_requests_receiver (receiver_id, status),
  INDEX idx_requests_sender (sender_id, status),
  FOREIGN KEY (sender_id) REFERENCES students(snuid) ON DELETE CASCADE,
  FOREIGN KEY (receiver_id) REFERENCES students(snuid) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS matches (
  match_id INT AUTO_INCREMENT PRIMARY KEY,
  student_1 VARCHAR(5),
  student_2 VARCHAR(5),
  matched_on DATETIME DEFAULT CURRENT_TIMESTAMP,
  is_active BOOLEAN DEFAULT TRUE,
  UNIQUE (student_1, student_2),
  FOREIGN KEY (student_1) REFERENCES students(snuid) ON DELETE CASCADE,
  FOREIGN KEY (student_2) REFERENCES students(snuid) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS sessiontopics (
  request_id INT,
  topic_id INT,
  PRIMARY KEY (request_id, topic_id),
  FOREIGN KEY (request_id) REFERENCES matchrequests(request_id) ON DELETE CASCADE,
  FOREIGN KEY (topic_id) REFERENCES topics(topic_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS sessioncourses (
  request_id INT,
  course VARCHAR(20),
  PRIMARY KEY (request_id, course),
  FOREIGN KEY (request_id) REFERENCES matchrequests(request_id) ON DELETE CASCADE,
  FOREIGN KEY (course) REFERENCES courses(course) ON DELETE CASCADE
);
