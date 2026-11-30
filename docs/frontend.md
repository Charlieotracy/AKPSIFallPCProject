# Frontend - Arya (P1)

## My Contribution

I worked on the frontend of Jev, specifically the Chrome
extension and how users interact with the scheduling assistant.

I used React, TypeScript, WXT and Tailwind CSS to build the
side panel.

## What I Worked On

### Chat Interface

- Set up the Chrome extension and side panel.
- Built the main chat interface where users can enter requests.
- Added quick actions for courses, exams, UHS and tickets.
- Added loading states, progress messages and error handling.
- Prevented users from submitting multiple requests at once.

### Scheduling and Confirmation

- Created reusable cards to display scheduling options.
- Added example fit scores to show how ranked results would look.
- Built a confirmation dialog before a simulated booking.
- Separated search requests from booking requests.
- Made sure ticket results do not have a purchase option.

### Watches and Settings

- Built the watches page with pause, resume and delete buttons.
- Added settings for preferred scheduling times and notifications.
- Used localStorage so settings and demo watches are saved
  when the side panel is closed.
- Added information about privacy, permissions and UW login.

### Backend Integration

- Created an API client to communicate with the FastAPI backend.
- Added methods for sending chat requests and retrieving tasks.
- Created a React hook to handle follow-up questions, task IDs,
  task versions and module clarification.
- Added demo and live API modes.
- Added backend connection status and error handling.

## Main Files

- App.tsx - Main interface and application state.
- mockBackend.ts - Simulated scheduling responses.
- apiClient.ts - HTTP requests to the backend.
- useBackendChat.ts - Backend conversation and task state.
- types.ts - Shared TypeScript interfaces.
- CandidateCard.tsx - Displays scheduling options.
- ConfirmDialog.tsx - Handles user confirmation.
- WatchesPage.tsx - Watch management interface.
- SettingsPage.tsx - User preferences and settings.

## Development Process

One of the main challenges was building the frontend while
the backend was still being developed. I started with a mock
backend so I could work on and test the interface without
waiting for the other parts of the project.

Once the chat endpoint was available, I added an API client
based on the backend's request and response structure.

I kept the API client separate from the UI so changes to
the backend would not require rewriting the interface.

I also separated the interface into smaller components
instead of putting everything into App.tsx.

For booking, I wanted users to explicitly confirm their
selection rather than have the assistant immediately
execute an action.

## Testing

- TypeScript compilation passed.
- Production build passed.
- Extension successfully launched in Chrome.
- Tested quick actions and the simulated booking flow.

## Remaining Integration

The frontend can currently demonstrate the scheduling flow
using mock data. The live API client has been implemented
but still needs to be tested with the integrated backend.

Watches and settings currently use local storage.
Live monitoring, notifications, calendar integration,
actual booking and automated UW login still depend on
the other parts of the project.

## Running the Frontend

From the extension directory:

    npm install
    npm run dev

To check for TypeScript errors:

    npm run compile

To build the extension:

    npm run build

The API client currently uses http://127.0.0.1:8000.

## Integration update (finish/fixture-demo)

The side panel now runs against the integrated backend by default (**Live**; the header toggle
switches to the original simulated **Demo**):

- Chat → `/chat`, then `/tasks/{id}/run`; cards come from the backend with real preference
  fit, reasons and availability. Open-only searches show full sections separately with a
  "Watch for an open seat" button.
- The confirm dialog requests a single-use token (`/confirm`); the CBTF content script asks the
  backend to consume it before clicking Reserve on the saved fixture page; the backend verifies
  the confirmation page and the panel shows the reservation with an `.ics` download.
- Watches and alerts come from the backend (pause, resume, check now, delete); Settings saves
  preferences to the backend and holds the backend URL and API token.
- `apiClient.ts` now re-exports `lib/api.ts`, shared with the background worker.
