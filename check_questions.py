"""Check if questions exist in database"""
import sqlite3
import config

conn = sqlite3.connect(config.DATABASE_PATH)
cur = conn.cursor()

# Check total questions
cur.execute('SELECT COUNT(*) FROM questions')
count = cur.fetchone()[0]
print(f'Total questions in database: {count}')

if count > 0:
    cur.execute('SELECT id, domain, question_text FROM questions LIMIT 5')
    print('\nSample questions:')
    for row in cur.fetchall():
        print(f'  ID: {row[0]}, Domain: {row[1]}, Question: {row[2][:60]}...')
else:
    print('\nNo questions found in database!')
    print('Need to seed questions.')

conn.close()



