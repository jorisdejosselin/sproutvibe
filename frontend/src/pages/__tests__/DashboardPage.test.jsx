import { describe, it, expect, beforeEach, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import DashboardPage from '../DashboardPage'

vi.mock('../../hooks/useAuth', () => ({ useAuth: () => ({ user: { name: 'Test User' } }) }))
vi.mock('../../api/notifications', () => ({ getVapidPublicKey: vi.fn(), subscribeUser: vi.fn() }))
vi.mock('../../api/plants', () => ({
  getPlants: vi.fn().mockResolvedValue([{ id: 1, name: 'Fern' }]),
  getHealthSummary: vi.fn().mockResolvedValue([]),
}))
vi.mock('../../api/watering', () => ({
  getDueTasks: vi.fn(),
  markDone: vi.fn(),
  getScheduleSummary: vi.fn().mockResolvedValue([]),
  snoozeSchedule: vi.fn(),
}))

import { getDueTasks, markDone, snoozeSchedule } from '../../api/watering'

const at = (days) => new Date(Date.now() + days * 86400000).toISOString()
const task = (over = {}) => ({
  id: 10, plant_id: 1, task_type: 'water', frequency_days: 7,
  next_due_at: at(-1), snoozed_until: null, ...over,
})

describe('DashboardPage due tasks', () => {
  beforeEach(() => vi.clearAllMocks())

  const renderWith = async (...tasks) => {
    getDueTasks.mockResolvedValue(tasks)
    render(<MemoryRouter><DashboardPage /></MemoryRouter>)
    await screen.findAllByRole('button', { name: 'Done' })
  }

  it('postpones a watering when the soil is still wet', async () => {
    snoozeSchedule.mockResolvedValue(task({ next_due_at: at(2), snoozed_until: at(2) }))
    await renderWith(task())
    await userEvent.click(screen.getByRole('button', { name: 'Still wet' }))
    expect(snoozeSchedule).toHaveBeenCalledWith(1, 10)
    expect(markDone).not.toHaveBeenCalled()
    expect(await screen.findByRole('status')).toHaveTextContent('check Fern again in 2 days')
    expect(screen.queryByRole('button', { name: 'Done' })).not.toBeInTheDocument()
  })

  it('only offers "still wet" for watering', async () => {
    await renderWith(task({ task_type: 'fertilize' }))
    expect(screen.queryByRole('button', { name: 'Still wet' })).not.toBeInTheDocument()
  })
})
