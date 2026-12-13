import { Center, Loader } from "@mantine/core";
import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth";
import { AppLayout } from "./components/AppLayout";
import { AccountsPage } from "./pages/AccountsPage";
import { BudgetPage } from "./pages/BudgetPage";
import { CategoriesPage } from "./pages/CategoriesPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ImportPage } from "./pages/ImportPage";
import { ImportReviewPage } from "./pages/ImportReviewPage";
import { InvestmentsPage } from "./pages/InvestmentsPage";
import { CapturePage } from "./pages/CapturePage";
import { CommutePage } from "./pages/CommutePage";
import { ForecastPage } from "./pages/ForecastPage";
import { InsightsPage } from "./pages/InsightsPage";
import { LoansPage } from "./pages/LoansPage";
import { ReceiptsPage } from "./pages/ReceiptsPage";
import { LoginPage } from "./pages/LoginPage";
import { PayeesPage } from "./pages/PayeesPage";
import { ReconcilePage } from "./pages/ReconcilePage";
import { RegisterPage } from "./pages/RegisterPage";
import { ReportsPage } from "./pages/ReportsPage";
import { RulesPage } from "./pages/RulesPage";
import { SchedulesPage } from "./pages/SchedulesPage";
import { SettingsPage } from "./pages/SettingsPage";

function RequireAuth({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  if (loading)
    return (
      <Center mih="100vh">
        <Loader />
      </Center>
    );
  return me ? children : <Navigate to="/login" replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route index element={<DashboardPage />} />
        <Route path="accounts" element={<AccountsPage />} />
        <Route path="accounts/:accountId" element={<RegisterPage />} />
        <Route path="accounts/:accountId/reconcile" element={<ReconcilePage />} />
        <Route path="schedules" element={<SchedulesPage />} />
        <Route path="categories" element={<CategoriesPage />} />
        <Route path="payees" element={<PayeesPage />} />
        <Route path="budget" element={<BudgetPage />} />
        <Route path="investments" element={<InvestmentsPage />} />
        <Route path="capture" element={<CapturePage />} />
        <Route path="receipts" element={<ReceiptsPage />} />
        <Route path="forecast" element={<ForecastPage />} />
        <Route path="commute" element={<CommutePage />} />
        <Route path="insights" element={<InsightsPage />} />
        <Route path="loans" element={<LoansPage />} />
        <Route path="loans/:loanId" element={<LoansPage />} />
        <Route path="import" element={<ImportPage />} />
        <Route path="import/:batchId" element={<ImportReviewPage />} />
        <Route path="rules" element={<RulesPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="reports/:report" element={<ReportsPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
