# Task - GIS Mapping Dashboard

A tactical infrastructure mapping dashboard with real-time geographic visualization capabilities. Built with React + Leaflet frontend and Python FastAPI backend.

## 📋 Project Overview

**Domain:** GIS/Mapping Dashboard  
**Primary Focus:** Tactical Infrastructure Mapping (Pakistan-India Border)  
**Theme:** Dark Mode  
**Archetype:** Performance Pro (Tactical/Command Center Variant)

This application provides comprehensive geographic information system capabilities with advanced mapping features, infrastructure tracking, and real-time data visualization.

## 🏗️ Architecture

```
┌─────────────────────────────────────────┐
│         Frontend (React + Leaflet)      │
│  • Radix UI Components                  │
│  • Tailwind CSS Styling                 │
│  • Real-time Map Visualization          │
└──────────────┬──────────────────────────┘
               │
               ├─── HTTP/REST API
               │
┌──────────────▼──────────────────────────┐
│      Backend (Python FastAPI)           │
│  • Async Request Handling               │
│  • Database Integration                 │
│  • Authentication & Authorization       │
└─────────────────────────────────────────┘
```

## 📁 Project Structure

```
Task/
├── frontend/                 # React application
│   ├── src/
│   │   ├── components/      # Reusable UI components
│   │   │   └── ui/         # Radix UI component library
│   │   ├── hooks/          # Custom React hooks
│   │   ├── lib/            # Utility functions
│   │   ├── App.js          # Main app component
│   │   └── index.js        # Entry point
│   ├── public/             # Static assets
│   ├── package.json        # Dependencies
│   └── tailwind.config.js  # Tailwind configuration
│
├── backend/                 # Python FastAPI application
│   ├── server.py           # Main server entry point
│   ├── requirements.txt    # Python dependencies
│   └── tests/              # Backend tests
│
├── tests/                   # Integration tests
├── design_guidelines.json  # Design system specifications
└── README.md              # This file
```

## 🎨 Design System

### Color Palette
- **Background:** `#0A0A0A` (Deep Black)
- **Surface Primary:** `#141414` (Charcoal)
- **Border:** `#27272A` (Dark Gray)
- **Text Primary:** `#FFFFFF` (White)
- **Text Secondary:** `#A1A1AA` (Light Gray)

### Accent Colors
- **Roads:** `#FF3B30` (Red)
- **Rivers:** `#007AFF` (Blue)
- **Bridges:** `#FF9F0A` (Orange)
- **Custom Pin:** `#34C759` (Green)

### Typography
- **Headings:** Chivo (sans-serif)
- **Body:** IBM Plex Sans (sans-serif)
- **Monospace:** IBM Plex Mono

## ⚙️ Tech Stack

### Frontend
- **React 19** - UI Framework
- **Leaflet** - Map library with react-leaflet bindings
- **Radix UI** - Component primitives
- **Tailwind CSS** - Utility-first styling
- **React Hook Form** - Form management
- **Axios** - HTTP client

### Backend
- **FastAPI** - Python web framework
- **Python 3.x** - Language runtime
- **Async Support** - For high-performance operations

## 🚀 Getting Started

### Prerequisites
- **Node.js** (v16+) - For frontend
- **Python** (v3.9+) - For backend
- **npm** or **yarn** - Package manager

### Installation

#### 1. Clone the Repository
```bash
git clone https://github.com/Farha-n/Task.git
cd Task
```

#### 2. Frontend Setup
```bash
cd frontend
npm install
```

#### 3. Backend Setup
```bash
cd ../backend
pip install -r requirements.txt
```

### Running the Application

#### Development Mode

**Terminal 1 - Start Backend:**
```bash
cd backend
python server.py
```
Backend will run on `http://localhost:8000`

**Terminal 2 - Start Frontend:**
```bash
cd frontend
npm start
```
Frontend will run on `http://localhost:3000`

#### Build for Production

**Frontend:**
```bash
cd frontend
npm run build
```

**Backend:**
```bash
cd backend
# Install production dependencies
pip install -r requirements.txt
```

## 📝 Features

### Map Capabilities
- Real-time geographic visualization
- Infrastructure layer mapping
- Multi-layer support (roads, rivers, bridges)
- Custom marker placement
- Interactive controls

### UI Components
- Comprehensive Radix UI component library
- Dark mode optimized interface
- Glass-morphism effects for map widgets
- Responsive sidebar navigation
- Data tables and charts

### Infrastructure Support
- Bridge tracking and visualization
- River pathway mapping
- Road network visualization
- Custom pin placement system

## 🔧 Configuration

### Design Customization
Edit `design_guidelines.json` to modify:
- Color schemes
- Typography settings
- Layout spacing
- Component styles

### Environment Variables
Create `.env` files in frontend and backend directories as needed:

**Backend `.env`:**
```
DATABASE_URL=your_database_url
SECRET_KEY=your_secret_key
```

**Frontend `.env`:**
```
REACT_APP_API_URL=http://localhost:8000
```

## 📊 API Documentation

Once the backend is running, API documentation is available at:
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`

## 🧪 Testing

### Run Backend Tests
```bash
cd backend
pytest tests/
```

### Run Frontend Tests
```bash
cd frontend
npm test
```

## 📦 Dependencies

### Key Frontend Libraries
- react-leaflet (^5.0.0)
- @radix-ui/* (components)
- tailwindcss (styling)
- lucide-react (icons)
- axios (HTTP)

### Key Backend Libraries
- fastapi (web framework)
- aiohttp (async HTTP)
- pydantic (data validation)
- sqlalchemy (ORM)

## 🤝 Contributing

1. Create a new branch for your feature
2. Make your changes
3. Test thoroughly
4. Submit a pull request

## 📄 License

This project is licensed under the MIT License.

## 👤 Author

**Farha-n**  
[GitHub Profile](https://github.com/Farha-n)

## 📞 Support

For issues, feature requests, or questions, please open an issue on GitHub.

---

**Last Updated:** May 8, 2026
