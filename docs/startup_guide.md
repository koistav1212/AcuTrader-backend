Starting everything manually

Open three terminals and start them in this order. All settings come from backend/.env; the agent reads that same file.

1. Backend (port 4000)

cd /Users/koustavsarkar/Documents/mba_projects/AcuTrader-backend/backend && npm run dev

Wait for MongoDB Connected and AcuTrader API running on http://localhost:4000. About 15 seconds later it starts the catch-up forecast batch, skipping tickers whose forecast is less than 12 hours old. npm run dev restarts automatically when you edit code; use npm start for a single run without auto-restart.

2. Agent (port 8100)

cd /Users/koustavsarkar/Documents/mba_projects/AcuTrader-backend/agent && python3 -m uvicorn acutrader_agent.main:app --port 8100 --reload

Wait for Uvicorn running on http://127.0.0.1:8100. The first start takes longer because it loads the FinBERT model. Drop --reload if you don't want it restarting on code edits.

3. Frontend (port 3000)

cd /Users/koustavsarkar/Documents/mba_projects/nextjs-demo && npm run dev

Then open http://localhost:3000/stocks. It talks to the backend through NEXT_PUBLIC_API_BASE_URL in nextjs-demo/.env.

Check that all three are up