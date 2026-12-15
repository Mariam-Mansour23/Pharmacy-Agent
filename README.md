# 💊 Pharmacy AI Agent

An AI-powered pharmacy assistant that helps customers find medicines across pharmacy branches, check availability, explore alternatives, and request reservations through a conversational interface.

## 📌 Overview

Finding a specific medicine can be difficult when its availability varies between pharmacy branches.

The **Pharmacy AI Agent** addresses this problem by connecting customers to pharmacy inventory through an AI agent that understands their requests, retrieves relevant information, and performs pharmacy-related actions.

Customers can search for medicines, check stock availability, discover alternatives, and submit reservation requests. Pharmacists can review and manage these requests through the application.

## ✨ Key Features

- **Medicine Search:** Search for medicines using natural language.
- **Stock Availability:** Check medicine availability across pharmacy branches.
- **Alternative Medicines:** Find alternative options when a requested medicine is unavailable.
- **Customer Preferences:** Take customer preferences into consideration when retrieving results.
- **Medicine Cards:** Display medicine information in an organized interface.
- **Reservations:** Submit medicine reservation requests.
- **Pharmacist Dashboard:** Review and manage customer reservations.

## 🏗️ System Architecture

The system consists of three main layers:

1. **Streamlit Interface:** Provides the customer-facing chat interface, medicine cards, and pharmacist reservation dashboard.
2. **Pharmacy API:** Handles stock lookup, alternative medicine searches, customer preferences, and reservation operations.
3. **Data Pipeline:** Processes the Egyptian medicines dataset and prepares the pharmacy database.

The n8n agent connects the conversational interface to the pharmacy API, selecting the appropriate tools based on customer requests.

### Architecture Diagram

```mermaid
flowchart TD
    C[Customer] --> UI[Streamlit Interface]
    P[Pharmacist] --> UI

    UI --> AC[Agent Client]
    AC --> N[n8n AI Agent]
    WF[n8n Workflow] -.-> N

    N --> API[Pharmacy API]
    API --> DB[(Pharmacy Database)]

    API --> S[Stock Lookup]
    API --> A[Find Alternatives]
    API --> R[Reservations]
    API --> CP[Customer Preferences]

    UI --> MC[Medicine Cards]
    MC --> AC

    RAW[Egyptian Drugs JSON] --> CLEAN[Clean Data]
    CLEAN --> PARSE[Parse Strength]
    PARSE --> SEED[Seed Simulation]
    SEED --> DB
```

## ⚙️ Technologies Used

| Technology | Purpose |
|---|---|
| Python | Main application and backend logic |
| Streamlit | User interface |
| n8n | AI agent workflow and tool orchestration |
| Pharmacy API | Backend operations and database access |
| JSON | Source medicine dataset |
| Pharmacy Database | Stores medicine, inventory, preferences, and reservation data |

## 🔄 How It Works

### 1. Customer Interaction
The customer submits a medicine-related request through the Streamlit chat interface.

### 2. Agent Processing
The request is passed to the n8n AI agent, which determines the appropriate action and selects the required API tools.

### 3. Data Retrieval
The agent calls the Pharmacy API to retrieve stock information, search for alternatives, or access relevant customer preferences.

### 4. Results Display
The retrieved information is presented through the Streamlit interface using organized medicine cards.

### 5. Reservation Handling
Customers can request reservations through the interface. Reservation requests are stored in the database and made available for pharmacist review.

### 6. Pharmacist Review
Pharmacists can review reservation requests and manage their approval status.

## 🗂️ Project Structure

```text
pharmacy-agent/
│
├── app.py                  # Streamlit interface and agent client
├── api.py                  # Pharmacy API endpoints
├── My workflow.json        # n8n agent workflow
│
├── data/
│   └── egyptian-drugs.json # Source medicine dataset
│
├── scripts/
│   ├── clean_data.py       # Data cleaning
│   ├── parse_strength.py   # Medicine strength extraction
│   └── seed_sim.py         # Simulation data initialization
│
└── README.md
```

## 🚀 Getting Started

### Prerequisites

- Python installed.
- n8n instance.
- Access to the pharmacy database.
- Required Python dependencies.

### Installation

1. Clone the repository:

```bash
git clone https://github.com/mariam-mansour23/pharmacy-agent.git
cd pharmacy-agent
```

2. Create and activate a virtual environment:

```bash
python -m venv venv
```

Windows:

```bash
venv\Scripts\activate
```

3. Install the project dependencies:

```bash
pip install -r requirements.txt
```

4. Configure the database connection and any required environment variables.

5. Import `My workflow.json` into your n8n instance and configure the required connections and API access.

### Running the Application

Start the Pharmacy API using the project's configured API server, then launch the Streamlit interface:

```bash
streamlit run app.py
```

Make sure the n8n workflow, API, and database are configured and accessible before using the application.

## 🧪 Testing

The application can be tested using scenarios such as:

- Searching for a medicine and checking its availability.
- Searching for a medicine that is unavailable and checking alternative options.
- Submitting a reservation request.
- Reviewing and updating reservation requests through the pharmacist interface.
- Testing medicine searches using different names and languages.

## ⚠️ Disclaimer

This project is an academic software prototype designed to assist with medicine discovery and pharmacy reservations. It does not replace professional medical advice, diagnosis, or prescriptions. Medicine alternatives should be verified by a qualified pharmacist.

## 👩‍💻 Contributors

Developed as a university project by:
- Adham Samer
- Mariam Mansour
- Mohamed Mahmoud
- Mohamed Sherif

