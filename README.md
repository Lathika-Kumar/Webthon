# FloodTwin AI (Webathon 3.0, PS22)
Demo of an urban flood digital twin. The area, drains and ground levels are assumed values (backend/config.py).

## Run the backend
    cd backend
    python -m venv .venv
    .venv\Scripts\activate        # Mac/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    uvicorn main:app --reload

## Run the frontend (second terminal)
    cd frontend
    npm install
    npm run dev                   # open http://localhost:5173

## Tests
    cd backend && pytest
